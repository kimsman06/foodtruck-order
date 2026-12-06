"""[담당: analytics 에이전트] EventBridge → Firehose → S3, Glue, Athena, 통계 Lambda. 지금은 통계 함수 골격만 있다."""
from aws_cdk import aws_events as events
from constructs import Construct

from .base import Functions


class Analytics(Construct):
    def __init__(self, scope: Construct, construct_id: str, *, bus: events.IEventBus, functions: Functions) -> None:
        super().__init__(scope, construct_id)
        # GET /api/admin/stats 에 연결된다(api 구성 요소가 경로를 만든다)
        self.stats_fn = functions.make(self, "AdminStatsFn", "admin_stats", timeout_seconds=30)
