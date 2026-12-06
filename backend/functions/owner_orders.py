"""GET /api/owner/orders?status=&truckId=: 사업자 주문 보드용 트럭 주문 목록(최신순, GSI byTruck).

사업자는 토큰의 custom:truckId 트럭만 본다. 운영자는 ?truckId=로 아무 트럭이나 본다.
검증 스크립트 주문(testFlags.mockPg)은 보드에서 숨긴다. 단 부하 시연 트럭(DEMO_TRUCK_ID)은 부하 주문이 전부
모의 PG 주문이라 숨기면 보드가 비므로 모든 주문을 보여 준다.
"""
import os

from boto3.dynamodb.conditions import Attr, Key

from api_util import ApiError, handle, public_order, query_param, require_caller
from common import ORDERS, caller, is_admin, owns_truck, response

LIMIT = 100
DEMO_TRUCK_ID = os.environ.get("DEMO_TRUCK_ID", "truck-demo")
STATUSES = {"PENDING", "AWAITING_PAYMENT", "CONFIRMED", "COOKING", "READY", "COMPLETED", "CANCELLED"}


@handle
def handler(event, _ctx):
    who = require_caller(caller(event))
    truck_id = query_param(event, "truckId") or who.get("truckId")
    if not truck_id:
        if is_admin(who):
            raise ApiError(400, "BAD_REQUEST", "운영자는 truckId를 지정한다")
        raise ApiError(403, "FORBIDDEN", "트럭이 연결된 사업자 계정만 볼 수 있다")
    if not owns_truck(who, truck_id):
        raise ApiError(403, "FORBIDDEN", "자기 트럭 주문만 볼 수 있다")
    status = query_param(event, "status")
    if status and status not in STATUSES:
        raise ApiError(400, "BAD_REQUEST", f"status는 {sorted(STATUSES)} 중 하나다")

    kw = {"IndexName": "byTruck", "KeyConditionExpression": Key("truckId").eq(truck_id), "ScanIndexForward": False,
          "Limit": LIMIT}
    # 검증 스크립트 주문(testFlags.mockPg)은 사업자 보드에 보이지 않게 한다(시연 화면에 시험 주문이 섞이지 않게).
    # 시연 트럭은 부하 주문(모의 PG)을 보여 주는 것이 목적이라 거르지 않는다
    conditions = [] if truck_id == DEMO_TRUCK_ID else [Attr("testFlags.mockPg").not_exists()]
    if status:
        conditions.append(Attr("status").eq(status))
    if conditions:
        cond = conditions[0]
        for c in conditions[1:]:
            cond = cond & c
        kw["FilterExpression"] = cond
    # 필터는 읽은 뒤에 적용되므로, 원하는 개수가 찰 때까지(최대 5페이지) 이어 읽는다
    orders, start = [], None
    for _ in range(5):
        page = ORDERS.query(**kw, **({"ExclusiveStartKey": start} if start else {}))
        orders += page["Items"]
        start = page.get("LastEvaluatedKey")
        if not start or len(orders) >= LIMIT:
            break
    return response(200, {"orders": [public_order(o) for o in orders[:LIMIT]]})
