"""Saga 3단계: PG가 보고한 결제 금액을 주문 금액과 대조한 뒤 승인한다.

금액이 다르면 승인하지 않고 AmountMismatch로 보상 경로(재고 복구 → 주문 취소)에 들어간다.
주문 ID를 멱등 키로 써서 재시도돼도 주문당 승인 기록은 하나만 생긴다.

승인 전에 APPROVING 기록을 먼저 남긴다. 토스 승인이 시간 초과(PgUnavailable)로 끝나면 실제로 돈이 빠졌는지
알 수 없는데, 이 기록이 있어야 보상 단계(refund_payment)가 토스에 상태를 물어 필요하면 취소할 수 있다.
"""
import time

from botocore.exceptions import ClientError

import pg
from common import PAYMENTS, expires_at, flag, is_conditional_failure


class AmountMismatch(Exception):
    pass


def use_mock(event):
    # 검증 스크립트는 항상 testFlags(예: {"mockPg": true})를 보낸다. testFlags가 없는 실제 주문만 토스를 부른다
    flags = event.get("testFlags")
    return isinstance(flags, dict) and bool(flags)


def handler(event, _ctx):
    order_id = event["orderId"]
    expected = int(event["totalAmount"])
    reported = (event.get("payment") or {}).get("amount")
    payment_key = (event.get("payment") or {}).get("paymentKey", "")
    mock = use_mock(event)
    key = {"pk": f"PAY#{order_id}"}

    existing = PAYMENTS.get_item(Key=key, ConsistentRead=True).get("Item")
    if existing and existing.get("status") != "APPROVING":
        # 재시도로 다시 호출됐다. 이미 승인된 기록이 있으므로 두 번 승인하지 않는다
        return {**event, "paymentStatus": "ALREADY_APPROVED"}

    if reported is None or int(reported) != expected:
        raise AmountMismatch(f"결제 금액 불일치: 주문 {expected}, PG 보고 {reported} ({order_id})")

    if not existing:
        try:
            PAYMENTS.put_item(
                Item={**key, "orderId": order_id, "paymentKey": payment_key, "amount": expected,
                      "status": "APPROVING", "pgMode": "mock" if mock else "toss",
                      "createdAt": int(time.time() * 1000), "expiresAt": expires_at()},
                ConditionExpression="attribute_not_exists(pk)",
            )
        except ClientError as err:
            if not is_conditional_failure(err):
                raise
            # 동시에 들어온 다른 시도가 먼저 기록했다. 토스 멱등 키 덕분에 그대로 승인을 이어가도 한 번만 처리된다

    try:
        result = pg.approve(order_id, payment_key, expected, mock=mock, simulate=flag(event, "pgApprove"))
    except pg.PaymentDeclined:
        # 거절이면 돈이 빠지지 않았다. 보상 단계가 환불할 것이 없도록 기록을 지운다(T-3: 결제 기록 없음)
        _delete_if_approving(key)
        raise
    # PgUnavailable은 그대로 던진다. APPROVING 기록이 남아 재시도·보상 단계가 이어서 처리한다

    try:
        PAYMENTS.update_item(
            Key=key,
            UpdateExpression="SET #st = :a, approvedAt = :t, #m = :m, pgStatus = :ps",
            ConditionExpression="#st = :p",
            ExpressionAttributeNames={"#st": "status", "#m": "method"},
            ExpressionAttributeValues={":a": "APPROVED", ":p": "APPROVING", ":t": result["approvedAt"],
                                       ":m": result.get("method") or "UNKNOWN", ":ps": result.get("status") or "DONE"},
        )
    except ClientError as err:
        if not is_conditional_failure(err):
            raise
        return {**event, "paymentStatus": "ALREADY_APPROVED"}
    return {**event, "paymentStatus": "APPROVED"}


def _delete_if_approving(key):
    try:
        PAYMENTS.delete_item(Key=key, ConditionExpression="#st = :p",
                             ExpressionAttributeNames={"#st": "status"}, ExpressionAttributeValues={":p": "APPROVING"})
    except ClientError as err:
        if not is_conditional_failure(err):
            raise
