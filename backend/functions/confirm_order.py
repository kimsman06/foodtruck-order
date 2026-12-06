"""Saga 4단계: 주문을 CONFIRMED로 바꾸고 트럭별·날짜별 픽업 번호를 붙인다.

확정 이벤트는 따로 발행하지 않고 DB 변경 기록(Streams)에서 한 번만 만들어진다.
픽업 번호는 재시도돼도 바뀌지 않게, 주문에 이미 번호가 있으면 그 번호를 쓴다.
"""
import datetime

from botocore.exceptions import ClientError

from common import INVENTORY, ORDERS, flag, is_conditional_failure, order_key

KST = datetime.timezone(datetime.timedelta(hours=9))


class ConfirmFailed(Exception):
    pass


def _next_pickup_number(truck_id):
    day = datetime.datetime.now(KST).strftime("%Y%m%d")
    item = INVENTORY.update_item(
        Key={"pk": f"TRUCK#{truck_id}", "sk": f"PICKUP#{day}"},
        UpdateExpression="ADD seq :one",
        ExpressionAttributeValues={":one": 1},
        ReturnValues="UPDATED_NEW",
    )["Attributes"]
    return int(item["seq"])


def handler(event, _ctx):
    if flag(event, "confirm") == "fail":
        raise ConfirmFailed(f"주문 확정 실패(장애 주입): {event['orderId']}")
    key = order_key(event["orderId"])
    order = ORDERS.get_item(Key=key, ConsistentRead=True)["Item"]
    if order.get("status") == "CONFIRMED":
        return {**event, "status": "CONFIRMED", "pickupNumber": int(order.get("pickupNumber", 0))}
    pickup = int(order["pickupNumber"]) if order.get("pickupNumber") else _next_pickup_number(event["truckId"])
    try:
        ORDERS.update_item(
            Key=key,
            UpdateExpression="SET #st = :c, stage = :done, pickupNumber = :n REMOVE taskToken",
            ConditionExpression="#st = :w",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={":c": "CONFIRMED", ":w": "AWAITING_PAYMENT", ":done": "DONE", ":n": pickup},
        )
    except ClientError as err:
        if not is_conditional_failure(err):
            raise
        current = ORDERS.get_item(Key=key, ConsistentRead=True)["Item"]["status"]
        if current != "CONFIRMED":
            raise ConfirmFailed(f"확정할 수 없는 상태: {current}")
    return {**event, "status": "CONFIRMED", "pickupNumber": pickup}
