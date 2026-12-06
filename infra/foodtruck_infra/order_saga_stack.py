"""푸드트럭 주문 플랫폼 전체 스택. 구성 요소는 constructs/ 아래 파일별로 나뉘어 있고, 여기서는 연결만 한다."""
from aws_cdk import CfnOutput, Stack, Tags
from constructs import Construct

from .constructs.analytics import Analytics
from .constructs.api import Api
from .constructs.auth import Auth
from .constructs.base import Functions
from .constructs.data import Data
from .constructs.events import OrderEvents
from .constructs.hosting import Hosting
from .constructs.live import Live
from .constructs.observability import Observability
from .constructs.payments import Payments
from .constructs.realtime import Realtime
from .constructs.saga import OrderSaga


class OrderSagaStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, *, payment_timeout_seconds: int,
                 web_acl_arn: str | None = None, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)
        Tags.of(self).add("Project", "foodtruck-order")

        data = Data(self, "Data")
        CfnOutput(self, "InventoryTableName", value=data.inventory.table_name, description="scripts/seed.py가 트럭과 메뉴를 넣는다")
        # 결제 대기 기본 시간. 휴대폰 카드앱 인증까지 고려해 시연값은 10분이다(검증 스크립트는 주문별로 60초를 쓴다)
        functions = Functions({**data.env, "PAYMENT_TIMEOUT_SECONDS": str(payment_timeout_seconds)})
        order_events = OrderEvents(self, "Events", orders=data.orders)
        saga = OrderSaga(self, "Saga", data=data, functions=functions, payment_timeout_seconds=payment_timeout_seconds)

        # ── auth / api ──
        auth = Auth(self, "Auth", functions=functions)

        # ── payments ──
        # 토스 시크릿 키(Secrets Manager)와 클라이언트 키(SSM, config.json으로 내려줌)
        payments = Payments(self, "Payments", payment_functions=[saga.pay_fn, saga.refund_fn])

        # ── analytics ──
        analytics = Analytics(self, "Analytics", bus=order_events.bus, functions=functions)

        # ── realtime ──
        realtime = Realtime(self, "Realtime", data=data, functions=functions, bus=order_events.bus, auth=auth)

        # ── live ──
        # 운영자 실시간 현황: 이벤트 버스 → 집계 Lambda → 카운터 테이블, GET /api/admin/live 함수
        live = Live(self, "Live", data=data, functions=functions, bus=order_events.bus)

        # ── api ──
        api = Api(self, "Api", data=data, functions=functions, state_machine=saga.state_machine, auth=auth,
                  stats_fn=analytics.stats_fn, live_fn=live.admin_fn)

        # ── hosting ──
        hosting = Hosting(self, "Hosting", api=api, auth=auth, realtime=realtime, toss_client_key=payments.client_key_value,
                          web_acl_arn=web_acl_arn)

        # ── observability ──
        Observability(self, "Observability", resources={
            "state_machine": saga.state_machine,
            "manual_refund_queue": saga.manual_refund_queue,
            "notify_failure_queue": realtime.notify_failures,
            "notify_rule_dlq": realtime.rule_dlq,
            "rest_api": api.rest_api,
            "distribution": hosting.distribution,
            "analytics_rule_dlq": analytics.rule_dlq,
            "delivery_stream": analytics.delivery_stream,
            # 구성 요소 아래의 Lambda 함수는 Observability가 찾아 쓴다(보상 함수 오류 경보)
            "function_groups": {"saga": saga, "api": api, "realtime": realtime, "analytics": analytics},
            # 부하 시연 대시보드의 WAF 위젯(us-east-1 지표). 이미 받는 ARN에서 이름을 잘라 써서 리전 간 참조가 늘지 않는다
            "web_acl_arn": web_acl_arn,
        })

        CfnOutput(self, "CloudFrontUrl", value=hosting.url)
        CfnOutput(self, "ApiUrl", value=api.rest_api.url, description="직접 호출 차단(403) 확인용. 클라이언트는 CloudFrontUrl을 쓴다")
        CfnOutput(self, "StateMachineArn", value=saga.state_machine.state_machine_arn)
        CfnOutput(self, "ManualRefundQueueUrl", value=saga.manual_refund_queue.queue_url)
        CfnOutput(self, "NotifyFailureQueueUrl", value=realtime.notify_failures.queue_url)
        CfnOutput(self, "NotifyRuleDlqUrl", value=realtime.rule_dlq.queue_url)
        CfnOutput(self, "UserPoolId", value=auth.user_pool.user_pool_id)
        CfnOutput(self, "UserPoolClientId", value=auth.user_pool_client.user_pool_client_id)
        CfnOutput(self, "WebSocketUrl", value=realtime.ws_url, description="wss://.../prod?token=<ID 토큰>")
