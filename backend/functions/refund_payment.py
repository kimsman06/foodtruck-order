"""보상 단계: 승인된 결제가 있을 때만 PG에 취소(환불)를 요청한다. 승인 기록이 없으면 할 일이 없다."""
import time

from botocore.exceptions import ClientError

import pg
from common import PAYMENTS, flag, is_conditional_failure


def handler(event, _ctx):
    order_id = event["orderId"]
    payment = PAYMENTS.get_item(Key={"pk": f"PAY#{order_id}"}, ConsistentRead=True).get("Item")
    if not payment or payment.get("status") != "APPROVED":
        return {**event, "refund": "NOTHING_TO_REFUND"}

    reason = (event.get("error") or {}).get("Error", "OrderCancelled")
    pg.cancel(payment.get("paymentKey", ""), int(payment.get("amount", 0)), reason, simulate=flag(event, "refund"))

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
