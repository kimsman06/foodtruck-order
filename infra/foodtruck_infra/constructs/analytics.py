"""[담당: analytics 에이전트] 주문 이벤트 → Firehose → S3 → Glue/Athena, 운영자 통계 Lambda.

설계 원칙: "개인정보를 뺀 이벤트만 S3에 남긴다". 이벤트 버스의 detail은 DynamoDB 스트림 레코드 전체라
customerId, testFlags, (있다면) taskToken까지 들어 있다. 규칙의 입력 변환기에서 통계에 필요한 필드만 골라
평평한 JSON 한 줄로 만든 뒤 Firehose로 보낸다. 원본 이벤트는 분석 버킷에 절대 쓰지 않는다.
"""
from aws_cdk import (
    Duration, RemovalPolicy, Size, Stack, TimeZone,
    aws_athena as athena, aws_events as events, aws_events_targets as targets, aws_glue as glue,
    aws_iam as iam, aws_kinesisfirehose as firehose, aws_logs as logs, aws_s3 as s3, aws_sqs as sqs,
)
from constructs import Construct

from .base import Functions
from .events import DETAIL_TYPE, EVENT_SOURCE

# 통계에 쓰는 상태만 S3에 남긴다(결제 완료, 취소, 픽업 완료). PENDING/COOKING 등은 저장 비용만 늘린다
ANALYTICS_STATUSES = ["CONFIRMED", "CANCELLED", "COMPLETED"]
EVENTS_PREFIX = "events/"
RESULTS_PREFIX = "athena-results/"

# 입력 변환기 변수. DynamoDB JSON이라 문자열은 .S, 숫자는 .N(문자열로 온다)에 있다.
# items는 [{M:{menuId:{S},qty:{N},unitPrice:{N},name:{S}}}] 이므로 와일드카드로 menuId와 qty만 뽑아
# 같은 길이의 배열 두 개(menuIds, qtys)로 남긴다(메뉴 이름·단가는 통계에 필요 없어 버린다)
_IMG = "$.detail.dynamodb.NewImage"
INPUT_PATHS = {
    "orderId": f"{_IMG}.orderId.S",
    "truckId": f"{_IMG}.truckId.S",
    "status": f"{_IMG}.status.S",
    "totalAmount": f"{_IMG}.totalAmount.N",
    "createdAt": f"{_IMG}.createdAt.N",
    "cancelReason": f"{_IMG}.cancelReason.S",
    "menuIds": f"{_IMG}.items.L[*].M.menuId.S",
    "qtys": f"{_IMG}.items.L[*].M.qty.N",
    "eventTime": "$.time",
    # 검증 스크립트 주문(testers 계정, testFlags.mockPg)은 "true", 실제 주문은 경로가 없어 "". 통계 기본값에서 뺀다
    "isTest": f"{_IMG}.testFlags.M.mockPg.BOOL",
}
# 문자열 변수는 따옴표 안에 넣는다. 경로가 없는 값(예: 확정 이벤트의 cancelReason)도 "" 로 남아 JSON이 깨지지 않는다.
# 배열 변수(menuIds, qtys)는 따옴표 없이 넣어야 JSON 배열 그대로 들어간다(EventBridge 문서의 규칙).
# 숫자(totalAmount, createdAt)도 문자열로 남기고 Athena에서 TRY_CAST 한다(.N 값이 문자열이기 때문)
INPUT_TEMPLATE = (
    '{"orderId":"<orderId>","truckId":"<truckId>","status":"<status>","totalAmount":"<totalAmount>",'
    '"menuIds":<menuIds>,"qtys":<qtys>,"cancelReason":"<cancelReason>","createdAt":"<createdAt>",'
    '"eventTime":"<eventTime>","isTest":"<isTest>"}'
)

# Glue 열 이름은 소문자다. OpenX JSON SerDe는 기본적으로 키를 대소문자 구분 없이 맞춘다
COLUMNS = [
    ("orderid", "string"), ("truckid", "string"), ("status", "string"), ("totalamount", "string"),
    ("menuids", "array<string>"), ("qtys", "array<string>"), ("cancelreason", "string"),
    ("createdat", "string"), ("eventtime", "string"), ("istest", "string"),
]


class Analytics(Construct):
    def __init__(self, scope: Construct, construct_id: str, *, bus: events.IEventBus, functions: Functions) -> None:
        super().__init__(scope, construct_id)
        stack = Stack.of(self)

        # ── 분석 버킷: 비공개, SSE-S3, TLS 강제, 90일 뒤 삭제 ───────────────────────────
        self.bucket = s3.Bucket(
            self, "AnalyticsBucket",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            removal_policy=RemovalPolicy.DESTROY,
            auto_delete_objects=True,
            lifecycle_rules=[
                s3.LifecycleRule(id="ExpireEvents", prefix=EVENTS_PREFIX, expiration=Duration.days(90)),
                s3.LifecycleRule(id="ExpireErrors", prefix="errors/", expiration=Duration.days(14)),
                # 쿼리 결과는 다시 볼 일이 없어 짧게 둔다
                s3.LifecycleRule(id="ExpireAthenaResults", prefix=RESULTS_PREFIX, expiration=Duration.days(7)),
                s3.LifecycleRule(id="AbortMultipart", abort_incomplete_multipart_upload_after=Duration.days(1)),
            ],
        )

        # ── Firehose(Direct PUT) → S3 ────────────────────────────────────────────
        # 줄바꿈 문제: EventBridge가 Firehose에 넣는 레코드에는 끝에 줄바꿈이 없어 객체 안에서 JSON이 이어 붙는다
        # ({..}{..}). Athena JSON SerDe는 한 줄에 한 레코드를 읽으므로 첫 레코드만 읽히거나 오류가 난다.
        # Firehose 내장 처리기 AppendDelimiterToRecord(S3 대상의 "New line delimiter" 옵션)를 쓴다.
        # 동적 파티셔닝 없이 쓸 수 있고(Firehose 개발자 안내서의 S3 대상 설정, CDK 2.277 예제 모두 동적 파티셔닝 없음),
        # 변환 Lambda를 두는 방법보다 함수·호출 요금·실패 경로가 없어 가장 싸고 단순하다.
        # 동적 파티셔닝은 켜지 않는다(GB·객체당 추가 요금, 최소 버퍼 64 MiB). 날짜 파티션은 !{timestamp}로 충분하다
        firehose_logs = logs.LogGroup(self, "FirehoseLogs", retention=logs.RetentionDays.ONE_WEEK,
                                      removal_policy=RemovalPolicy.DESTROY)
        self.delivery_stream = firehose.DeliveryStream(
            self, "OrderEventsStream",
            destination=firehose.S3Bucket(
                self.bucket,
                # dt는 한국 시간 날짜다. 운영자는 KST 날짜로 통계를 보므로 파티션도 KST로 맞춘다
                data_output_prefix=f"{EVENTS_PREFIX}dt=!{{timestamp:yyyy-MM-dd}}/",
                error_output_prefix="errors/!{firehose:error-output-type}/dt=!{timestamp:yyyy-MM-dd}/",
                time_zone=TimeZone.ASIA_SEOUL,
                # 시연에서 주문 후 1~2분 안에 통계에 보이도록 최소 버퍼(60초)를 쓴다. 이벤트가 작아 크기 조건은 거의 닿지 않는다
                buffering_interval=Duration.seconds(60),
                buffering_size=Size.mebibytes(1),
                processors=[firehose.AppendDelimiterToRecordProcessor()],
                logging_config=firehose.EnableLogging(firehose_logs),
            ),
        )

        # ── 이벤트 규칙: 통계용 상태만 골라 개인정보 없는 레코드로 바꿔 보낸다 ────────────
        # Firehose로 못 보낸 이벤트는 DLQ에 남긴다(관측 구성 요소가 경보를 건다)
        self.rule_dlq = sqs.Queue(self, "AnalyticsRuleDlq", retention_period=Duration.days(14),
                                  encryption=sqs.QueueEncryption.SQS_MANAGED, enforce_ssl=True)
        rule = events.Rule(
            self, "OrderAnalyticsRule",
            event_bus=bus,
            event_pattern=events.EventPattern(
                source=[EVENT_SOURCE], detail_type=[DETAIL_TYPE],
                detail={"dynamodb": {"NewImage": {"status": {"S": ANALYTICS_STATUSES}}}},
            ),
        )
        rule.add_target(targets.FirehoseDeliveryStream(
            self.delivery_stream,
            # 자리표시용 입력. 실제 입력 변환기는 아래 재정의로 넣는다. CDK의 from_object는 문자열 변수를 따옴표 없이 넣어
            # 값이 없는 경로(cancelReason 등)에서 JSON이 깨질 수 있어 템플릿을 직접 쓴다
            message=events.RuleTargetInput.from_object({}),
        ))
        cfn_rule: events.CfnRule = rule.node.default_child
        cfn_rule.add_property_deletion_override("Targets.0.Input")
        cfn_rule.add_property_override("Targets.0.InputTransformer",
                                       {"InputPathsMap": INPUT_PATHS, "InputTemplate": INPUT_TEMPLATE})
        cfn_rule.add_property_override("Targets.0.DeadLetterConfig", {"Arn": self.rule_dlq.queue_arn})
        cfn_rule.add_property_override("Targets.0.RetryPolicy",
                                       {"MaximumRetryAttempts": 8, "MaximumEventAgeInSeconds": 7200})
        self.rule_dlq.add_to_resource_policy(iam.PolicyStatement(
            actions=["sqs:SendMessage"], resources=[self.rule_dlq.queue_arn],
            principals=[iam.ServicePrincipal("events.amazonaws.com")],
            conditions={"ArnEquals": {"aws:SourceArn": rule.rule_arn}},
        ))

        # ── Glue 데이터 카탈로그: 파티션 투영(dt)으로 크롤러·파티션 추가 없이 바로 조회 ─────
        self.database_name = f"{stack.stack_name.lower()}_analytics"
        self.table_name = "order_events"
        database = glue.CfnDatabase(
            self, "AnalyticsDatabase", catalog_id=stack.account,
            database_input=glue.CfnDatabase.DatabaseInputProperty(
                name=self.database_name, description="주문 이벤트(개인정보 제외) 분석용 데이터베이스"),
        )
        location = f"s3://{self.bucket.bucket_name}/{EVENTS_PREFIX}"
        table = glue.CfnTable(
            self, "OrderEventsTable", catalog_id=stack.account, database_name=self.database_name,
            table_input=glue.CfnTable.TableInputProperty(
                name=self.table_name,
                description="Firehose가 쓴 주문 상태 이벤트. 숫자는 문자열로 저장되어 있어 TRY_CAST로 읽는다",
                table_type="EXTERNAL_TABLE",
                partition_keys=[glue.CfnTable.ColumnProperty(name="dt", type="string")],
                parameters={
                    "EXTERNAL": "TRUE",
                    "classification": "json",
                    "projection.enabled": "true",
                    "projection.dt.type": "date",
                    "projection.dt.format": "yyyy-MM-dd",
                    # 투영 날짜는 UTC로 만들어진다. dt는 KST라 자정~09시에는 KST 오늘이 UTC 내일이므로 하루 더 연다
                    "projection.dt.range": "2026-12-01,NOW+1DAYS",
                    "projection.dt.interval": "1",
                    "projection.dt.interval.unit": "DAYS",
                    "storage.location.template": f"{location}dt=${{dt}}/",
                },
                storage_descriptor=glue.CfnTable.StorageDescriptorProperty(
                    location=location,
                    columns=[glue.CfnTable.ColumnProperty(name=n, type=t) for n, t in COLUMNS],
                    input_format="org.apache.hadoop.mapred.TextInputFormat",
                    output_format="org.apache.hadoop.hive.ql.io.HiveIgnoreKeyTextOutputFormat",
                    serde_info=glue.CfnTable.SerdeInfoProperty(
                        serialization_library="org.openx.data.jsonserde.JsonSerDe",
                        # 줄 하나가 깨져도 쿼리 전체가 실패하지 않게 한다
                        parameters={"ignore.malformed.json": "true"},
                    ),
                ),
            ),
        )
        table.node.add_dependency(database)

        # ── Athena 작업 그룹: 결과 위치·암호화 강제, 쿼리당 1 GB 스캔 상한 ────────────────
        self.workgroup_name = f"{stack.stack_name}-analytics"
        workgroup = athena.CfnWorkGroup(
            self, "AnalyticsWorkGroup",
            name=self.workgroup_name,
            description="운영자 통계(GET /api/admin/stats) 전용",
            # 결과 파일이 남아 있어도 스택 삭제가 막히지 않게 한다
            recursive_delete_option=True,
            state="ENABLED",
            work_group_configuration=athena.CfnWorkGroup.WorkGroupConfigurationProperty(
                enforce_work_group_configuration=True,
                bytes_scanned_cutoff_per_query=1024 ** 3,
                publish_cloud_watch_metrics_enabled=True,
                engine_version=athena.CfnWorkGroup.EngineVersionProperty(
                    selected_engine_version="Athena engine version 3"),
                result_configuration=athena.CfnWorkGroup.ResultConfigurationProperty(
                    output_location=f"s3://{self.bucket.bucket_name}/{RESULTS_PREFIX}",
                    encryption_configuration=athena.CfnWorkGroup.EncryptionConfigurationProperty(
                        encryption_option="SSE_S3"),
                ),
            ),
        )
        workgroup.apply_removal_policy(RemovalPolicy.DESTROY)

        # ── 통계 Lambda: GET /api/admin/stats (api 구성 요소가 경로를 만든다) ──────────────
        # API Gateway 한도 29초 안에서 Athena를 최대 20초 기다린다
        self.stats_fn = functions.make(self, "AdminStatsFn", "admin_stats", timeout_seconds=30, environment={
            "ATHENA_WORKGROUP": self.workgroup_name,
            "GLUE_DATABASE": self.database_name,
            "GLUE_TABLE": self.table_name,
        })
        self._grant_stats(stack, self.stats_fn)

    def _grant_stats(self, stack: Stack, fn) -> None:
        """통계 함수 최소 권한: 이 작업 그룹, 이 DB·테이블, 버킷의 events/ 읽기와 athena-results/ 읽기·쓰기."""
        partition = stack.partition
        region, account = stack.region, stack.account
        fn.add_to_role_policy(iam.PolicyStatement(
            actions=["athena:StartQueryExecution", "athena:GetQueryExecution", "athena:GetQueryResults",
                     "athena:StopQueryExecution"],
            resources=[f"arn:{partition}:athena:{region}:{account}:workgroup/{self.workgroup_name}"],
        ))
        fn.add_to_role_policy(iam.PolicyStatement(
            actions=["glue:GetDatabase", "glue:GetTable", "glue:GetPartition", "glue:GetPartitions"],
            resources=[
                f"arn:{partition}:glue:{region}:{account}:catalog",
                f"arn:{partition}:glue:{region}:{account}:database/{self.database_name}",
                f"arn:{partition}:glue:{region}:{account}:table/{self.database_name}/{self.table_name}",
            ],
        ))
        # Athena는 호출자 권한으로 원본을 읽고 결과를 쓴다
        # 버킷 목록 조회는 접두사 조건을 걸지 않는다. Athena가 내부적으로 쓰는 접두사 형태가 바뀌어도 쿼리가 깨지지 않게 하고,
        # 이 버킷에는 개인정보 없는 이벤트와 쿼리 결과만 있어 객체 이름 목록이 보여도 위험이 작다
        fn.add_to_role_policy(iam.PolicyStatement(
            actions=["s3:GetBucketLocation", "s3:ListBucket", "s3:ListBucketMultipartUploads"],
            resources=[self.bucket.bucket_arn],
        ))
        fn.add_to_role_policy(iam.PolicyStatement(
            actions=["s3:GetObject"], resources=[self.bucket.arn_for_objects(f"{EVENTS_PREFIX}*")],
        ))
        fn.add_to_role_policy(iam.PolicyStatement(
            actions=["s3:GetObject", "s3:PutObject", "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts"],
            resources=[self.bucket.arn_for_objects(f"{RESULTS_PREFIX}*")],
        ))
