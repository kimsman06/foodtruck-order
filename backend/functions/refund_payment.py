"""보상 단계: 승인된 결제가 있을 때만 PG에 취소(환불)를 요청한다. 승인 기록이 없으면 할 일이 없다.

APPROVING 기록은 승인 결과를 모르는 상태(토스 시간 초과 등)다. 이때는 토스에 실제 상태를 물어
돈이 빠졌으면(DONE) 취소하고, 아니면 기록만 지운다.
"""
import time

from botocore.exceptions import ClientError

import pg
from common import PAYMENTS, flag, is_conditional_failure
from process_payment import use_mock


def handler(event, _ctx):
    order_id = event["orderId"]
    key = {"pk": f"PAY#{order_id}"}
    payment = PAYMENTS.get_item(Key=key, ConsistentRead=True).get("Item")
    status = (payment or {}).get("status")
    if status not in ("APPROVED", "APPROVING"):
        return {**event, "refund": "NOTHING_TO_REFUND"}

    # 승인 때 쓴 방식을 따른다. 기록에 없으면(이전 버전 기록) Saga 입력의 testFlags로 판단한다
    mock = payment["pgMode"] == "mock" if payment.get("pgMode") else use_mock(event)
    payment_key = payment.get("paymentKey", "")
    amount = int(payment.get("amount", 0))

    if status == "APPROVING":
        charged = (not mock and bool(payment_key)
                   and pg.lookup(payment_key, order_id=order_id, error_cls=pg.RefundFailed).get("status") == "DONE")
        if not charged:
            _delete_if(key, "APPROVING")
            return {**event, "refund": "NOTHING_TO_REFUND"}

    reason = (event.get("error") or {}).get("Error", "OrderCancelled")
    pg.cancel(payment_key, amount, f"주문 취소: {reason}", mock=mock, simulate=flag(event, "refund"),
              idempotency_key=f"cancel-{order_id}", order_id=order_id)

    try:
        PAYMENTS.update_item(
            Key=key,
            UpdateExpression="SET #st = :r, refundedAt = :t",
            ConditionExpression="#st = :prev",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={":r": "REFUNDED", ":prev": status, ":t": int(time.time() * 1000)},
        )
    except ClientError as err:
        if not is_conditional_failure(err):
            raise
        return {**event, "refund": "ALREADY_REFUNDED"}
    return {**event, "refund": "REFUNDED"}


def _delete_if(key, status):
    try:
        PAYMENTS.delete_item(Key=key, ConditionExpression="#st = :s",
                             ExpressionAttributeNames={"#st": "status"}, ExpressionAttributeValues={":s": status})
    except ClientError as err:
        if not is_conditional_failure(err):
            raise
