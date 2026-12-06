"""보상 마지막 단계: 주문을 CANCELLED로 바꾸고 실패 원인을 화면용 코드로 남긴다."""
from botocore.exceptions import ClientError

from common import ORDERS, is_conditional_failure, order_key

# Step Functions 오류 이름 → 취소 사유 코드(docs/PLAN.md '응답 세부 규칙'). 원래 오류 이름은 cancelError에 남긴다
REASON_CODES = {
    "OutOfStock": "SOLD_OUT",
    "States.Timeout": "PAYMENT_TIMEOUT",
    "PaymentDeclined": "PAYMENT_FAILED",
    "PaymentFailed": "PAYMENT_FAILED",
    "PaymentCanceled": "PAYMENT_CANCELED",
    "AmountMismatch": "AMOUNT_MISMATCH",
    "ConfirmFailed": "CONFIRM_FAILED",
}


def handler(event, _ctx):
    error = (event.get("error") or {}).get("Error", "Unknown")
    reason = REASON_CODES.get(error, "UNKNOWN")
    try:
        ORDERS.update_item(
            Key=order_key(event["orderId"]),
            UpdateExpression="SET #st = :c, stage = :done, cancelReason = :r, cancelError = :e REMOVE taskToken",
            ConditionExpression="#st IN (:p, :w)",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={":c": "CANCELLED", ":p": "PENDING", ":w": "AWAITING_PAYMENT", ":done": "DONE",
                                       ":r": reason, ":e": error},
        )
    except ClientError as err:
        if not is_conditional_failure(err):
            raise
    return {**event, "status": "CANCELLED", "cancelReason": reason}
