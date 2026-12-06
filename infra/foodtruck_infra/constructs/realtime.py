"""[담당: realtime 에이전트] 주문 상태 알림. 지금은 기존 알림(Notifications 테이블 기록)만 옮겨 두었다.

WebSocket API, $connect 권한 부여자, 연결 테이블, postToConnection 전송을 이 파일에 추가한다.
"""
from aws_cdk import Duration, aws_events as events, aws_events_targets as targets, aws_lambda_destinations as destinations, aws_sqs as sqs
from constructs import Construct

from .auth import Auth
from .base import Functions
from .data import Data
from .events import DETAIL_TYPE, EVENT_SOURCE


class Realtime(Construct):
    def __init__(self, scope: Construct, construct_id: str, *, data: Data, functions: Functions,
                 bus: events.IEventBus, auth: Auth) -> None:
        super().__init__(scope, construct_id)
        self.rule_dlq = sqs.Queue(self, "NotifyRuleDlq", retention_period=Duration.days(14))
        self.notify_failures = sqs.Queue(self, "NotifyFailureQueue", retention_period=Duration.days(14))
        self.notify_fn = functions.make(self, "NotifyFn", "notify",
                                        on_failure=destinations.SqsDestination(self.notify_failures), retry_attempts=2)
        data.notifications.grant_read_write_data(self.notify_fn)
        events.Rule(
            self, "OrderStatusChangedRule",
            event_bus=bus,
            event_pattern=events.EventPattern(source=[EVENT_SOURCE], detail_type=[DETAIL_TYPE]),
            targets=[targets.LambdaFunction(self.notify_fn, dead_letter_queue=self.rule_dlq, retry_attempts=8,
                                            max_event_age=Duration.hours(2))],
        )
        # WebSocket API를 만들면 wss://.../prod 주소를 넣는다(config.json의 wsUrl)
        self.ws_url: str | None = None
