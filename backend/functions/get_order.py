"""GET /api/orders/{orderId}: 주문 상태 조회.

주문한 고객, 그 트럭 사업자, 운영자만 볼 수 있다. 응답 범위는 호출자에 따라 다르다.
- 모두: 계약 필드만 거른 주문(api_util.public_order)
- 주문한 고객: customerKey, paymentDeadline, 마스킹한 전화번호(contact)
- testers·admins: 검증용 재고 예약·결제·알림 기록
"""
from boto3.dynamodb.conditions import Key

from api_util import ApiError, customer_key, handle, path_param, public_order, require_caller
from common import (CONTACTS, INVENTORY, NOTIFICATIONS, ORDERS, PAYMENTS, can_use_test_flags, caller, mask_phone,
                    order_key, owns_truck, reservation_key, response)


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
    view = public_order(order)
    body = {"order": view}
    if order.get("customerId") == who["sub"]:
        # 다른 탭·기기에서 결제를 이어 할 때 쓴다(docs/PLAN.md). 사업자·운영자 응답에는 넣지 않는다
        view["customerKey"] = customer_key(order["customerId"])
        if order.get("paymentDeadline"):
            view["paymentDeadline"] = order["paymentDeadline"]
        # 전화번호는 마스킹해도 주문한 본인에게만 보여 준다
        contact = CONTACTS.get_item(Key=order_key(order_id), ConsistentRead=True).get("Item") or {}
        body["contact"] = {"phone": mask_phone(contact.get("phone"))}
    if can_use_test_flags(who):
        # 검증 스크립트용 기록(재고 예약·결제·알림). 일반 고객·사업자 응답에는 넣지 않는다
        reservation = INVENTORY.get_item(Key=reservation_key(order["truckId"], order_id), ConsistentRead=True).get("Item")
        payment = PAYMENTS.get_item(Key={"pk": f"PAY#{order_id}"}, ConsistentRead=True).get("Item")
        notes = NOTIFICATIONS.query(KeyConditionExpression=Key("pk").eq(order_id), ConsistentRead=True)["Items"]
        body.update({
            "reservationHeld": reservation is not None,
            "payment": payment,
            "notifications": [{"status": n["sk"], "delivered": n.get("delivered", 0),
                               "duplicatesIgnored": n.get("duplicates", 0)} for n in notes],
        })
    return response(200, body)
