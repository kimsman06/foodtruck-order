"""보상 단계: 승인된 결제가 있을 때만 취소(환불)한다. 승인 기록이 없으면 할 일이 없다."""
import time

from botocore.exceptions import ClientError

from common import PAYMENTS, flag, is_conditional_failure


class RefundFailed(Exception):
    pass


def handler(event, _ctx):
    order_id = event["orderId"]
    payment = PAYMENTS.get_item(Key={"pk": f"PAY#{order_id}"}, ConsistentRead=True).get("Item")
    if not payment or payment.get("status") != "APPROVED":
        return {**event, "refund": "NOTHING_TO_REFUND"}
    if flag(event, "refund") == "fail":
        raise RefundFailed(f"PG 환불 실패: {order_id}")

    try:
        PAYMENTS.update_item(
            Key={"pk": f"PAY#{order_id}"},
            UpdateExpression="SET #st = :r, refundedAt = :t",
            ConditionExpression="#st = :a",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={":r": "REFUNDED", ":a": "APPROVED", ":t": int(time.time() * 1000)},
        )
    except ClientError as err:
        if not is_conditional_failure(err):
            raise
        return {**event, "refund": "ALREADY_REFUNDED"}
    return {**event, "refund": "REFUNDED"}
