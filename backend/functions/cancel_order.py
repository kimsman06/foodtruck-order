"""보상 마지막 단계: 주문을 CANCELLED로 바꾸고 실패 원인을 남긴다."""
from botocore.exceptions import ClientError

from common import ORDERS, is_conditional_failure, order_key


def handler(event, _ctx):
    error = event.get("error") or {}
    reason = error.get("Error", "Unknown")
    try:
        ORDERS.update_item(
            Key=order_key(event["orderId"]),
            UpdateExpression="SET #st = :c, stage = :done, cancelReason = :r REMOVE taskToken",
            ConditionExpression="#st IN (:p, :w)",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={":c": "CANCELLED", ":p": "PENDING", ":w": "AWAITING_PAYMENT", ":done": "DONE",
                                       ":r": reason},
        )
    except ClientError as err:
        if not is_conditional_failure(err):
            raise
    return {**event, "status": "CANCELLED", "cancelReason": reason}
