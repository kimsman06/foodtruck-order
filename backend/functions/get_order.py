"""GET /api/orders/{orderId}: 주문 상태와 함께 검증에 필요한 예약·결제·알림 기록을 돌려준다.

주문한 고객, 그 트럭 사업자, 운영자만 볼 수 있다. 작업 토큰과 전화번호 원문은 내보내지 않는다.
"""
from boto3.dynamodb.conditions import Key

from api_util import ApiError, customer_key, handle, path_param, public_order, require_caller
from common import (CONTACTS, INVENTORY, NOTIFICATIONS, ORDERS, PAYMENTS, caller, mask_phone, order_key, owns_truck,
                    reservation_key, response)


def can_view(who, order):
    return order.get("customerId") == who["sub"] or owns_truck(who, order.get("truckId"))


@handle
def handler(event, _ctx):
    who = require_caller(caller(event))
    order_id = path_param(event, "orderId")
    order = ORDERS.get_item(Key=order_key(order_id), ConsistentRead=True).get("Item")
    if not order:
        raise ApiError(404, "NOT_FOUND", "주문이 없다")
    if not can_view(who, order):
        raise ApiError(403, "FORBIDDEN", "이 주문을 볼 권한이 없다")
    contact = CONTACTS.get_item(Key=order_key(order_id), ConsistentRead=True).get("Item") or {}
    reservation = INVENTORY.get_item(Key=reservation_key(order["truckId"], order_id), ConsistentRead=True).get("Item")
    payment = PAYMENTS.get_item(Key={"pk": f"PAY#{order_id}"}, ConsistentRead=True).get("Item")
    notes = NOTIFICATIONS.query(KeyConditionExpression=Key("pk").eq(order_id), ConsistentRead=True)["Items"]
    view = public_order(order)
    if order.get("customerId") == who["sub"]:
        # 다른 탭·기기에서 결제를 이어 할 때 쓴다(docs/PLAN.md). 사업자·운영자 응답에는 넣지 않는다
        view["customerKey"] = customer_key(order["customerId"])
        if order.get("paymentDeadline"):
            view["paymentDeadline"] = order["paymentDeadline"]
    return response(200, {
        "order": view,
        "contact": {"phone": mask_phone(contact.get("phone"))},
        "reservationHeld": reservation is not None,
        "payment": payment,
        "notifications": [{"status": n["sk"], "delivered": n.get("delivered", 0), "duplicatesIgnored": n.get("duplicates", 0)} for n in notes],
    })
