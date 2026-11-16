"""PG 연동부. 지금은 모의 PG이며, 토스페이먼츠 테스트 키로 바꿀 때 approve와 cancel만 교체한다.

실제 연동 시 approve는 POST /v1/payments/confirm(paymentKey, orderId, amount)를,
cancel은 POST /v1/payments/{paymentKey}/cancel(cancelReason)을 호출하고,
실패 응답은 아래 예외로 바꿔 던진다. Step Functions는 예외 클래스 이름으로 재시도·보상을 고른다.
"""
import time


class PaymentDeclined(Exception):
    pass


class RefundFailed(Exception):
    pass


def approve(order_id, payment_key, amount, *, simulate=None):
    """결제 승인. 금액 검증은 호출하는 쪽에서 끝낸 뒤 서버가 계산한 금액으로 부른다."""
    if simulate == "fail":
        raise PaymentDeclined(f"PG 승인 거절: {order_id}")
    return {"paymentKey": payment_key, "approvedAmount": amount, "approvedAt": int(time.time() * 1000)}


def cancel(payment_key, amount, reason, *, simulate=None):
    """승인된 결제 전액 취소(환불)."""
    if simulate == "fail":
        raise RefundFailed(f"PG 환불 실패: {payment_key}")
    return {"canceledAmount": amount, "cancelReason": reason, "canceledAt": int(time.time() * 1000)}
