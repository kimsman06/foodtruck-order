"""PATCH /api/orders/{orderId}/status: 사업자의 상태 변경. 자기 트럭 주문(운영자는 모든 주문)이고 허용된 이전 상태일 때만 바뀐다."""
from botocore.exceptions import ClientError

from api_util import ApiError, handle, json_body, path_param, require_caller
from common import ORDERS, caller, is_conditional_failure, order_key, owns_truck, response

ALLOWED_FROM = {
    "COOKING": ["CONFIRMED"],
    "READY": ["COOKING"],
    "COMPLETED": ["READY"],
}


@handle
def handler(event, _ctx):
    who = require_caller(caller(event))
    order_id = path_param(event, "orderId")
    target = json_body(event).get("status")
    if target not in ALLOWED_FROM:
        raise ApiError(400, "BAD_REQUEST", f"바꿀 수 있는 상태: {list(ALLOWED_FROM)}")
    order = ORDERS.get_item(Key=order_key(order_id), ConsistentRead=True).get("Item")
    if not order:
        raise ApiError(404, "NOT_FOUND", "주문이 없다")
    if not owns_truck(who, order.get("truckId")):
        raise ApiError(403, "FORBIDDEN", "자기 트럭 주문만 바꿀 수 있다")

    sources = ALLOWED_FROM[target]
    values = {f":f{i}": s for i, s in enumerate(sources)}
    try:
        # 읽은 뒤 다른 요청이 먼저 바꿨을 수 있으므로 이전 상태는 조건부 쓰기로 다시 확인한다
        ORDERS.update_item(
            Key=order_key(order_id),
            UpdateExpression="SET #st = :t",
            ConditionExpression=f"#st IN ({', '.join(values)})",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={":t": target, **values},
        )
    except ClientError as err:
        if not is_conditional_failure(err):
            raise
        raise ApiError(409, "INVALID_TRANSITION", f"{sources} 상태에서만 {target}(으)로 바꿀 수 있다")
    return response(200, {"orderId": order_id, "status": target})
