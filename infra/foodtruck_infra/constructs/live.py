"""운영자 실시간 현황(설계 4.4 DynamoDB 집계): 주문 이벤트 버스 규칙 → 집계 Lambda → 카운터 테이블.

Athena 통계는 Firehose 버퍼 때문에 1~2분 늦다. 부하 시연에서는 주문이 몰리는 모습을 몇 초 안에 보여야 해서
상태 변경마다 카운터를 올려 두고 GET /api/admin/live(admin_live)가 읽기만 한다.

카운터 테이블: pk=DAY#{YYYY-MM-DD}, sk=TRUCK#{truckId}#{조각}(orders, confirmed, cancelled, revenue, updatedAt)
              pk=SEEN#{orderId}, sk={CREATED|CONFIRMED|CANCELLED}: 중복 전달 표시(TTL 3일)
"""
from aws_cdk import Duration, RemovalPolicy, aws_dynamodb as ddb, aws_events as events, aws_events_targets as targets, aws_sqs as sqs
from constructs import Construct

from .base import Functions
from .data import Data
from .events import DETAIL_TYPE, EVENT_SOURCE

# 카운터를 바꾸는 상태만 받는다(COOKING·READY 등은 집계 Lambda를 부를 필요가 없다)
COUNTED_STATUSES = ["PENDING", "CONFIRMED", "CANCELLED"]


class Live(Construct):
    def __init__(self, scope: Construct, construct_id: str, *, data: Data, functions: Functions,
                 bus: events.IEventBus) -> None:
        super().__init__(scope, construct_id)
        S = ddb.AttributeType.STRING
        self.table = ddb.TableV2(
            self, "LiveCounters",
            partition_key=ddb.Attribute(name="pk", type=S),
            sort_key=ddb.Attribute(name="sk", type=S),
            billing=ddb.Billing.on_demand(),
            removal_policy=RemovalPolicy.DESTROY,
            time_to_live_attribute="ttl",
        )
        env = {"LIVE_TABLE": self.table.table_name}

        # 규칙 전달 실패와 Lambda 비동기 재시도 소진을 한 대기열에 모은다(관측 구성 요소가 경보를 걸 수 있게 노출)
        self.dlq = sqs.Queue(self, "LiveAggregateDlq", retention_period=Duration.days(14),
                             encryption=sqs.QueueEncryption.SQS_MANAGED, enforce_ssl=True)
        self.aggregate_fn = functions.make(self, "LiveAggregateFn", "live_aggregate", environment=env,
                                           retry_attempts=2, dead_letter_queue=self.dlq)
        # 최소 권한: 표시 항목 Put과 카운터 Update(TransactWriteItems는 항목별 작업 권한으로 검사된다)
        self.table.grant(self.aggregate_fn, "dynamodb:PutItem", "dynamodb:UpdateItem")
        events.Rule(
            self, "LiveAggregateRule",
            event_bus=bus,
            event_pattern=events.EventPattern(
                source=[EVENT_SOURCE], detail_type=[DETAIL_TYPE],
                detail={"dynamodb": {"NewImage": {"status": {"S": COUNTED_STATUSES}}}},
            ),
            targets=[targets.LambdaFunction(self.aggregate_fn, dead_letter_queue=self.dlq, retry_attempts=8,
                                            max_event_age=Duration.hours(2))],
        )

        # GET /api/admin/live (api 구성 요소가 경로를 만든다). 읽기는 Query만 쓴다
        self.admin_fn = functions.make(self, "AdminLiveFn", "admin_live", environment=env)
        self.table.grant(self.admin_fn, "dynamodb:Query")
        data.inventory.grant(self.admin_fn, "dynamodb:Query")
        self.functions = [self.aggregate_fn, self.admin_fn]
