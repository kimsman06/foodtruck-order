"""PATCH /orders/{orderId}/status: 사업자의 상태 변경. 허용된 이전 상태일 때만 바뀐다."""
import json

from botocore.exceptions import ClientError

from common import ORDERS, is_conditional_failure, order_key, response

ALLOWED_FROM = {
    "COOKING": ["CONFIRMED"],
    "READY": ["COOKING"],
    "COMPLETED": ["READY"],
}


def handler(event, _ctx):
    order_id = event["pathParameters"]["orderId"]
    target = json.loads(event.get("body") or "{}").get("status")
    if target not in ALLOWED_FROM:
        return response(400, {"message": f"바꿀 수 있는 상태: {list(ALLOWED_FROM)}"})
    sources = ALLOWED_FROM[target]
    values = {f":f{i}": s for i, s in enumerate(sources)}
    try:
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
        return response(409, {"message": f"{sources} 상태에서만 {target}(으)로 바꿀 수 있다"})
    return response(200, {"orderId": order_id, "status": target})
