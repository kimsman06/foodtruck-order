"""[담당: analytics/observability 에이전트] CloudWatch 경보와 대시보드. 지금은 비어 있다."""
from constructs import Construct


class Observability(Construct):
    def __init__(self, scope: Construct, construct_id: str, *, resources: dict) -> None:
        super().__init__(scope, construct_id)
        self.resources = resources
