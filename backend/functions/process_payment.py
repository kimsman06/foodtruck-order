"""Saga 3단계: PG가 보고한 결제 금액을 주문 금액과 대조한 뒤 승인한다.

금액이 다르면 승인하지 않고 AmountMismatch로 보상 경로(재고 복구 → 주문 취소)에 들어간다.
주문 ID를 멱등 키로 써서 재시도돼도 주문당 승인 기록은 하나만 생긴다.
"""
from botocore.exceptions import ClientError

import pg
from common import PAYMENTS, expires_at, flag, is_conditional_failure


class AmountMismatch(Exception):
    pass


def handler(event, _ctx):
    order_id = event["orderId"]
    expected = int(event["totalAmount"])
    reported = (event.get("payment") or {}).get("amount")
    payment_key = (event.get("payment") or {}).get("paymentKey", "")

    existing = PAYMENTS.get_item(Key={"pk": f"PAY#{order_id}"}, ConsistentRead=True).get("Item")
    if existing:
        # 재시도로 다시 호출됐다. 이미 승인된 기록이 있으므로 두 번 승인하지 않는다
        return {**event, "paymentStatus": "ALREADY_APPROVED"}

    if reported is None or int(reported) != expected:
        raise AmountMismatch(f"결제 금액 불일치: 주문 {expected}, PG 보고 {reported} ({order_id})")

    result = pg.approve(order_id, payment_key, expected, simulate=flag(event, "pgApprove"))
    try:
        PAYMENTS.put_item(
            Item={
                "pk": f"PAY#{order_id}",
                "orderId": order_id,
                "paymentKey": payment_key,
                "amount": expected,
                "status": "APPROVED",
                "approvedAt": result["approvedAt"],
                "expiresAt": expires_at(),
            },
            ConditionExpression="attribute_not_exists(pk)",
        )
    except ClientError as err:
        if not is_conditional_failure(err):
            raise
        return {**event, "paymentStatus": "ALREADY_APPROVED"}
    return {**event, "paymentStatus": "APPROVED"}
