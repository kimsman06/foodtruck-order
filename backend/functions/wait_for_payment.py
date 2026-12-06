"""Saga 2단계: 작업 토큰을 주문에 저장하고 상태를 AWAITING_PAYMENT로 바꾼 뒤 멈춘다.

프론트엔드는 이 상태를 보고 결제위젯을 띄우고, 결제 결과 API가 이 토큰으로 Saga를 다시 진행시킨다.
"""
import os
import time

from common import ORDERS, order_key

PAYMENT_TIMEOUT_SECONDS = int(os.environ.get("PAYMENT_TIMEOUT_SECONDS", "300"))


def handler(event, _ctx):
    ORDERS.update_item(
        Key=order_key(event["orderId"]),
        # 결제 마감 시각(epoch ms)은 Step Functions 작업 제한 시간과 같다. 재시도로 다시 와도 처음 값을 유지한다
        UpdateExpression="SET taskToken = :t, stage = :s, #st = :s, paymentDeadline = if_not_exists(paymentDeadline, :d)",
        ConditionExpression="#st IN (:pending, :s)",
        ExpressionAttributeNames={"#st": "status"},
        ExpressionAttributeValues={":t": event["taskToken"], ":s": "AWAITING_PAYMENT", ":pending": "PENDING",
                                   ":d": int(time.time() * 1000) + int(event.get("timeoutSeconds") or PAYMENT_TIMEOUT_SECONDS) * 1000},
    )
    return {"stored": True}
