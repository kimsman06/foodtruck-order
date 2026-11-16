"""GET /orders/{orderId}: 주문 상태와 함께 검증에 필요한 예약·결제·알림 기록을 돌려준다."""
from boto3.dynamodb.conditions import Key

from common import CONTACTS, INVENTORY, NOTIFICATIONS, ORDERS, PAYMENTS, mask_phone, order_key, reservation_key, response


def handler(event, _ctx):
    order_id = event["pathParameters"]["orderId"]
    order = ORDERS.get_item(Key=order_key(order_id), ConsistentRead=True).get("Item")
    if not order:
        return response(404, {"message": "주문이 없다"})
    order.pop("taskToken", None)
    contact = CONTACTS.get_item(Key=order_key(order_id), ConsistentRead=True).get("Item") or {}
    reservation = INVENTORY.get_item(Key=reservation_key(order["truckId"], order_id), ConsistentRead=True).get("Item")
    payment = PAYMENTS.get_item(Key={"pk": f"PAY#{order_id}"}, ConsistentRead=True).get("Item")
    notes = NOTIFICATIONS.query(KeyConditionExpression=Key("pk").eq(order_id), ConsistentRead=True)["Items"]
    return response(200, {
        "order": order,
        "contact": {"phone": mask_phone(contact.get("phone"))},
        "reservationHeld": reservation is not None,
        "payment": payment,
        "notifications": [{"status": n["sk"], "delivered": n.get("delivered", 0), "duplicatesIgnored": n.get("duplicates", 0)} for n in notes],
    })
