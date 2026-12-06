"""GET /api/owner/orders?status=&truckId=: 사업자 주문 보드용 트럭 주문 목록(최신순, GSI byTruck).

사업자는 토큰의 custom:truckId 트럭만 본다. 운영자는 ?truckId=로 아무 트럭이나 본다.
"""
from boto3.dynamodb.conditions import Attr, Key

from api_util import ApiError, handle, public_order, query_param, require_caller
from common import ORDERS, caller, is_admin, owns_truck, response

LIMIT = 100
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
    # 검증 스크립트 주문(testFlags.mockPg)은 사업자 보드에 보이지 않게 한다(시연 화면에 시험 주문이 섞이지 않게)
    real_only = Attr("testFlags.mockPg").not_exists()
    kw["FilterExpression"] = real_only & Attr("status").eq(status) if status else real_only
    # 필터는 읽은 뒤에 적용되므로, 원하는 개수가 찰 때까지(최대 5페이지) 이어 읽는다
    orders, start = [], None
    for _ in range(5):
        page = ORDERS.query(**kw, **({"ExclusiveStartKey": start} if start else {}))
        orders += page["Items"]
        start = page.get("LastEvaluatedKey")
        if not start or len(orders) >= LIMIT:
            break
    return response(200, {"orders": [public_order(o) for o in orders[:LIMIT]]})
