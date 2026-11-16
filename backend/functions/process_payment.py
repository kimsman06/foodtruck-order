"""Saga 3단계: 모의 PG 승인. 주문 ID를 멱등 키로 써서 주문당 승인 기록이 하나만 생기게 한다."""
import time

from botocore.exceptions import ClientError

from common import PAYMENTS, flag, is_conditional_failure


class PaymentDeclined(Exception):
    pass


def handler(event, _ctx):
    order_id = event["orderId"]
    if flag(event, "pgApprove") == "fail":
        raise PaymentDeclined(f"PG 승인 거절: {order_id}")

    try:
        PAYMENTS.put_item(
            Item={
                "pk": f"PAY#{order_id}",
                "orderId": order_id,
                "paymentKey": (event.get("payment") or {}).get("paymentKey", ""),
                "status": "APPROVED",
                "approvedAt": int(time.time() * 1000),
            },
            ConditionExpression="attribute_not_exists(pk)",
        )
    except ClientError as err:
        if not is_conditional_failure(err):
            raise
        # 재시도로 다시 호출됐다. 이미 승인된 기록이 있으므로 두 번 승인하지 않는다
        return {**event, "paymentStatus": "ALREADY_APPROVED"}
    return {**event, "paymentStatus": "APPROVED"}
