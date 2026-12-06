"""[담당: analytics/observability 에이전트] CloudWatch 경보와 대시보드.

무료 한도 안에서 운영한다: 경보 지표 10개(표준 해상도), 대시보드 3개(지표 50개까지). 지표 수학 경보는 들어가는
지표 수만큼 경보 지표로 센다. 지금 경보 지표는 9개다(대기열 4, API 1, Saga 실행 시간 초과 1, 보상 함수 오류 2, Firehose 1).

resources 키(order_saga_stack.py의 observability 블록이 넘긴다):
  state_machine, manual_refund_queue, notify_failure_queue, notify_rule_dlq, rest_api, distribution,
  analytics_rule_dlq, delivery_stream, function_groups({이름: 구성 요소}) — 없으면 그 경보·위젯만 건너뛴다.
"""
from aws_cdk import (
    Duration, Stack,
    aws_cloudwatch as cw, aws_cloudwatch_actions as cw_actions, aws_lambda as _lambda, aws_sns as sns,
    aws_sns_subscriptions as subs,
)
from constructs import Construct

FIVE_MIN = Duration.minutes(5)

# Saga의 보상 함수. 업무상 실패(품절·결제 거절·장애 주입)를 오류로 던지지 않고 "할 일이 없으면 지나가는" 함수라
# 이 함수들의 Lambda 오류는 곧 진짜 장애다(saga.py의 construct ID)
COMPENSATION_FN_IDS = ("ReleaseInventoryFn", "CancelOrderFn")


def _functions_under(scope: Construct) -> list[_lambda.Function]:
    return [c for c in scope.node.find_all() if isinstance(c, _lambda.Function)]


class Observability(Construct):
    def __init__(self, scope: Construct, construct_id: str, *, resources: dict) -> None:
        super().__init__(scope, construct_id)
        self.resources = resources
        stack = Stack.of(self)
        r = resources.get

        # 경보 알림: 기본은 알림 없음(콘솔에서 상태만 본다). -c alarmEmail=... 을 주면 SNS 주제와 이메일 구독을 만든다
        alarm_email = self.node.try_get_context("alarmEmail")
        topic = sns.Topic(self, "AlarmTopic") if alarm_email else None
        if topic:
            topic.add_subscription(subs.EmailSubscription(alarm_email))
        self.alarms: list[cw.Alarm] = []

        def alarm(name: str, metric: cw.IMetric, description: str, threshold: float = 0,
                  op=cw.ComparisonOperator.GREATER_THAN_THRESHOLD) -> None:
            a = cw.Alarm(
                self, name, metric=metric, threshold=threshold, comparison_operator=op,
                evaluation_periods=1, datapoints_to_alarm=1,
                # 지표가 없다 = 일이 없었다. 조용한 시간에 경보가 INSUFFICIENT_DATA로 흔들리지 않게 한다
                treat_missing_data=cw.TreatMissingData.NOT_BREACHING,
                alarm_description=description,
            )
            if topic:
                a.add_alarm_action(cw_actions.SnsAction(topic))
            self.alarms.append(a)

        # ── 1. 대기열: 메시지가 한 건이라도 쌓이면 사람이 봐야 한다 ─────────────────────
        queues = [
            ("ManualRefundQueue", r("manual_refund_queue"), "환불 자동 재시도 실패. 수동 환불이 필요하다"),
            ("NotifyFailureQueue", r("notify_failure_queue"), "알림 Lambda가 재시도 후에도 실패했다"),
            ("NotifyRuleDlq", r("notify_rule_dlq"), "이벤트 버스가 알림 Lambda를 호출하지 못했다"),
            ("AnalyticsRuleDlq", r("analytics_rule_dlq"), "이벤트 버스가 통계 Firehose로 보내지 못했다"),
        ]
        queues = [(n, q, d) for n, q, d in queues if q is not None]
        for name, queue, desc in queues:
            alarm(f"{name}NotEmpty",
                  queue.metric_approximate_number_of_messages_visible(period=FIVE_MIN, statistic="Maximum"), desc)

        # ── 2. REST API 5XX (ApiName + Stage 차원) ────────────────────────────────
        rest_api = r("rest_api")
        api_dims = None
        if rest_api is not None:
            api_dims = {"ApiName": rest_api.rest_api_name, "Stage": rest_api.deployment_stage.stage_name}
            alarm("Api5xx", self._api_metric(api_dims, "5XXError", "Sum"),
                  "REST API가 5XX를 돌려줬다(Lambda 오류·통합 실패·시간 초과)")

        # ── 3. Saga ───────────────────────────────────────────────────────────────
        # ExecutionsFailed는 쓰지 않는다. 품절·결제 거절·결제 시간 초과로 취소된 주문은 설계상 Fail 상태
        # (OrderCancelled)로 끝나므로 정상 업무에서도 매번 올라간다. 대신 진짜 장애만 드러내는 신호를 고른다.
        #   - ExecutionsTimedOut: 상태 머신 전체 시간(30분) 초과. 결제 대기 시간 초과는 작업 단위라 여기 안 잡힌다
        #   - 보상 함수(재고 복구·주문 취소) Lambda 오류: 업무 실패를 오류로 던지지 않는 함수라 오류 = 보상 경로 고장
        #   - 환불 실패는 수동 환불 대기열 경보(위 1번)가 잡는다
        # ExecutionsAborted는 사람이 직접 멈출 때만 생겨 경보 지표 한도를 아끼려고 대시보드에만 둔다
        state_machine = r("state_machine")
        if state_machine is not None:
            alarm("SagaTimedOut", state_machine.metric_timed_out(period=FIVE_MIN, statistic="Sum"),
                  "주문 Saga 실행이 전체 제한 시간(30분)을 넘겼다")
        saga_scope = (r("function_groups") or {}).get("saga")
        if saga_scope is not None:
            comp = [f for f in _functions_under(saga_scope) if f.node.id in COMPENSATION_FN_IDS]
            if comp:
                # 품절은 재고 복구 없이 곧장 주문 취소로 가서 한쪽 지표만 생긴다. FILL로 빈 값을 0으로 채워야 합이 계산된다
                using = {f"e{i}": f.metric_errors(period=FIVE_MIN, statistic="Sum") for i, f in enumerate(comp)}
                alarm("SagaCompensationErrors",
                      cw.MathExpression(expression=" + ".join(f"FILL({k}, 0)" for k in using), using_metrics=using, period=FIVE_MIN,
                                        label="보상 함수 오류 합계"),
                      "Saga 보상 함수(재고 복구·주문 취소)가 실패했다. 재고·주문 상태가 어긋났을 수 있다")

        # ── 4. Firehose: 들어온 이벤트가 S3에 15분 넘게 전달되지 않음 ─────────────────
        stream = r("delivery_stream")
        if stream is not None:
            alarm("AnalyticsDeliveryStale",
                  stream.metric("DeliveryToS3.DataFreshness", period=FIVE_MIN, statistic="Maximum"),
                  "통계 이벤트가 15분 넘게 S3에 전달되지 않았다", threshold=900)

        # ── 대시보드 ─────────────────────────────────────────────────────────────
        dash = cw.Dashboard(self, "Dashboard", default_interval=Duration.hours(3))
        row: list[cw.IWidget] = []
        if api_dims:
            row += [
                cw.GraphWidget(title="API 요청 수", width=6, left=[self._api_metric(api_dims, "Count", "Sum")]),
                cw.GraphWidget(title="API 지연(ms)", width=6, left=[
                    self._api_metric(api_dims, "Latency", "p50"), self._api_metric(api_dims, "Latency", "p90"),
                    self._api_metric(api_dims, "IntegrationLatency", "p90")]),
                cw.GraphWidget(title="API 4XX / 5XX", width=6, left=[
                    self._api_metric(api_dims, "4XXError", "Sum"), self._api_metric(api_dims, "5XXError", "Sum")]),
            ]
        row.append(cw.AlarmStatusWidget(title="경보 상태", width=6, alarms=self.alarms))
        dash.add_widgets(*row)

        row = []
        if state_machine is not None:
            row.append(cw.GraphWidget(title="주문 Saga 실행", width=8, left=[
                state_machine.metric_started(period=FIVE_MIN, label="시작"),
                state_machine.metric_succeeded(period=FIVE_MIN, label="확정(성공)"),
                state_machine.metric_failed(period=FIVE_MIN, label="취소 포함 실패"),
                state_machine.metric_timed_out(period=FIVE_MIN, label="시간 초과"),
                state_machine.metric_aborted(period=FIVE_MIN, label="중단"),
            ]))
        # Lambda는 함수가 많아 함수별 지표를 하나씩 넣으면 대시보드 무료 지표 수(50개)를 넘는다.
        # 이 스택 이름이 들어간 함수만 SEARCH 식 하나로 묶는다
        search = f"{{AWS/Lambda,FunctionName}} {stack.stack_name}"
        row += [
            cw.GraphWidget(title="Lambda 오류(함수별)", width=8, left=[cw.MathExpression(
                expression=f"SEARCH('{search} MetricName=\"Errors\"', 'Sum', 300)", using_metrics={},
                period=FIVE_MIN)]),
            cw.GraphWidget(title="Lambda 실행 시간 p90(ms, 함수별)", width=8, left=[cw.MathExpression(
                expression=f"SEARCH('{search} MetricName=\"Duration\"', 'p90', 300)", using_metrics={},
                period=FIVE_MIN)]),
        ]
        dash.add_widgets(*row)

        row = []
        if queues:
            row.append(cw.GraphWidget(title="대기열 깊이(보이는 메시지)", width=12, left=[
                q.metric_approximate_number_of_messages_visible(period=FIVE_MIN, statistic="Maximum", label=n)
                for n, q, _ in queues]))
        if stream is not None:
            row.append(cw.GraphWidget(
                title="통계 Firehose", width=12,
                left=[stream.metric_incoming_records(period=FIVE_MIN, statistic="Sum", label="받은 레코드"),
                      stream.metric("DeliveryToS3.Records", period=FIVE_MIN, statistic="Sum", label="S3 전달 레코드")],
                right=[stream.metric("DeliveryToS3.DataFreshness", period=FIVE_MIN, statistic="Maximum",
                                     label="전달 지연(초)")],
            ))
        if row:
            dash.add_widgets(*row)
        self.dashboard = dash

    @staticmethod
    def _api_metric(dims: dict, name: str, statistic: str) -> cw.Metric:
        return cw.Metric(namespace="AWS/ApiGateway", metric_name=name, dimensions_map=dims,
                         statistic=statistic, period=FIVE_MIN, label=f"{name} {statistic}")
