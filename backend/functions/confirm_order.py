"""Saga 4단계: 주문을 CONFIRMED로 바꾼다. 확정 이벤트는 따로 발행하지 않고 DB 변경 기록(Streams)에서 한 번만 만들어진다."""
from botocore.exceptions import ClientError

from common import ORDERS, flag, is_conditional_failure, order_key


class ConfirmFailed(Exception):
    pass


def handler(event, _ctx):
    if flag(event, "confirm") == "fail":
        raise ConfirmFailed(f"주문 확정 실패(장애 주입): {event['orderId']}")
    try:
        ORDERS.update_item(
            Key=order_key(event["orderId"]),
            UpdateExpression="SET #st = :c, stage = :done REMOVE taskToken",
            ConditionExpression="#st = :p",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={":c": "CONFIRMED", ":p": "PENDING", ":done": "DONE"},
        )
    except ClientError as err:
        if not is_conditional_failure(err):
            raise
        current = ORDERS.get_item(Key=order_key(event["orderId"]), ConsistentRead=True)["Item"]["status"]
        if current != "CONFIRMED":
            raise ConfirmFailed(f"확정할 수 없는 상태: {current}")
    return {**event, "status": "CONFIRMED"}
