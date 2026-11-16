"""Saga 2단계: 작업 토큰을 주문에 저장하고 멈춘다. 결제 결과 API가 이 토큰으로 Saga를 다시 진행시킨다."""
from common import ORDERS, order_key


def handler(event, _ctx):
    ORDERS.update_item(
        Key=order_key(event["orderId"]),
        UpdateExpression="SET taskToken = :t, stage = :s",
        ConditionExpression="#st = :pending",
        ExpressionAttributeNames={"#st": "status"},
        ExpressionAttributeValues={":t": event["taskToken"], ":s": "AWAITING_PAYMENT", ":pending": "PENDING"},
    )
    return {"stored": True}
