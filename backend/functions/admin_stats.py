"""[담당: analytics 에이전트] GET /api/admin/stats: Athena로 트럭별·시간대별 매출을 집계한다. 지금은 골격이다."""
from common import response


def handler(event, _ctx):
    return response(200, {"byTruck": [], "byHour": []})
