"""POST /orders: 메뉴 가격으로 금액을 계산하고, 멱등 키로 주문을 하나만 만든 뒤 주문 Saga를 시작한다.

멱등 키 처리 순서
1. 키를 CLAIMED 상태로 선점하고 주문 ID를 정한다(조건부 쓰기라 동시 요청 중 하나만 성공한다).
2. 주문 저장 → Saga 시작 → 키를 STARTED로 바꾼다.
같은 키로 다시 오면, STARTED면 기존 주문을 돌려주고 CLAIMED면 2단계를 이어서 한다.
주문 저장과 Saga 시작은 여러 번 해도 결과가 같으므로, 중간에 실패해도 '주문 없는 키'가 남지 않는다.
모든 응답은 주문이 저장된 뒤에 나가므로 받은 주문 ID로 바로 조회할 수 있다.
"""
import hashlib
import json
import os
import time
import uuid

import boto3
from botocore.exceptions import ClientError

from common import (CONTACTS, IDEMPOTENCY, INVENTORY, ORDERS, dumps, expires_at, is_conditional_failure, mask_phone,
                    menu_key, normalize_phone, order_key, response)

sfn = boto3.client("stepfunctions")
STATE_MACHINE_ARN = os.environ["STATE_MACHINE_ARN"]


class BadRequest(Exception):
    pass


def _header(event, name):
    headers = event.get("headers") or {}
    return next((v for k, v in headers.items() if k.lower() == name.lower()), None)


def _parse(body):
    truck_id = body.get("truckId")
    raw_items = body.get("items") or []
    if not truck_id or not isinstance(raw_items, list) or not raw_items:
        raise BadRequest("truckId와 items가 필요하다")

    # 같은 메뉴가 여러 줄로 오면 합친다(재고 트랜잭션에 같은 항목이 두 번 들어가면 실패한다)
    qty = {}
    for i in raw_items:
        try:
            menu_id, n = i["menuId"], int(i["qty"])
        except (KeyError, TypeError, ValueError):
            raise BadRequest("items의 menuId와 qty를 확인한다")
        if not menu_id or n <= 0:
            raise BadRequest("items의 menuId와 qty(1 이상)를 확인한다")
        qty[menu_id] = qty.get(menu_id, 0) + n

    phone = None
    if body.get("phone"):
        phone = normalize_phone(body["phone"])
        if not phone:
            raise BadRequest("phone 형식을 확인한다(예: 010-1234-5678)")

    return {
        "truckId": truck_id,
        "eventId": body.get("eventId", "festival-demo"),
        "qty": dict(sorted(qty.items())),
        "phone": phone,
        "testFlags": body.get("testFlags") or {},
    }


def _price(req):
    """클라이언트가 보낸 가격은 쓰지 않고 메뉴에 저장된 가격으로 합계를 낸다."""
    items, total = [], 0
    for menu_id, n in req["qty"].items():
        menu = INVENTORY.get_item(Key=menu_key(req["truckId"], menu_id), ConsistentRead=True).get("Item")
        if not menu or menu.get("price") is None:
            raise BadRequest(f"없는 메뉴다: {menu_id}")
        unit = int(menu["price"])
        items.append({"menuId": menu_id, "qty": n, "unitPrice": unit})
        total += unit * n
    return items, total


def _saga_input(order):
    # 저장된 주문에서 만들어, 같은 주문으로 몇 번을 시작해도 입력이 같게 한다. 전화번호는 넣지 않는다
    return json.dumps({
        "orderId": order["orderId"],
        "eventId": order["eventId"],
        "truckId": order["truckId"],
        "items": [{"menuId": i["menuId"], "qty": int(i["qty"]), "unitPrice": int(i["unitPrice"])} for i in order["items"]],
        "totalAmount": int(order["totalAmount"]),
        "testFlags": json.loads(dumps(order.get("testFlags") or {})),
    }, sort_keys=True, ensure_ascii=False)


def _save_and_start(order):
    try:
        ORDERS.put_item(Item=order, ConditionExpression="attribute_not_exists(pk)")
    except ClientError as err:
        if not is_conditional_failure(err):
            raise
        order = ORDERS.get_item(Key=order_key(order["orderId"]), ConsistentRead=True)["Item"]
    try:
        # 실행 이름이 주문 ID라 같은 주문으로 Saga가 두 번 돌지 않는다
        sfn.start_execution(stateMachineArn=STATE_MACHINE_ARN, name=order["orderId"], input=_saga_input(order))
    except sfn.exceptions.ExecutionAlreadyExists:
        pass
    return order


def handler(event, _ctx):
    key = _header(event, "Idempotency-Key")
    if not key:
        return response(400, {"message": "Idempotency-Key 헤더가 필요하다"})
    try:
        req = _parse(json.loads(event.get("body") or "{}"))
        items, total = _price(req)
    except json.JSONDecodeError:
        return response(400, {"message": "본문이 JSON 형식이 아니다"})
    except BadRequest as err:
        return response(400, {"message": str(err)})

    request_hash = hashlib.sha256(json.dumps(req, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    idem_key = {"pk": f"IDEMP#{key}"}
    order_id, duplicate = str(uuid.uuid4()), False
    try:
        IDEMPOTENCY.put_item(
            Item={**idem_key, "orderId": order_id, "state": "CLAIMED", "requestHash": request_hash,
                  "ttl": int(time.time()) + 86400},
            ConditionExpression="attribute_not_exists(pk)",
        )
    except ClientError as err:
        if not is_conditional_failure(err):
            raise
        existing = IDEMPOTENCY.get_item(Key=idem_key, ConsistentRead=True)["Item"]
        if existing.get("requestHash") != request_hash:
            return response(422, {"message": "같은 Idempotency-Key로 다른 주문 내용을 보냈다"})
        order_id, duplicate = existing["orderId"], True
        if existing.get("state") == "STARTED":
            order = ORDERS.get_item(Key=order_key(order_id), ConsistentRead=True)["Item"]
            return response(200, {"orderId": order_id, "status": order["status"],
                                  "totalAmount": int(order["totalAmount"]), "duplicate": True})

    now = time.time()
    order = {
        **order_key(order_id),
        "orderId": order_id,
        "eventId": req["eventId"],
        "truckId": req["truckId"],
        "items": items,
        "totalAmount": total,
        "testFlags": req["testFlags"],
        "status": "PENDING",
        "stage": "RESERVING",
        "createdAt": int(now * 1000),
        "expiresAt": expires_at(now),
    }
    if req["phone"]:
        # 주문보다 먼저 쓴다. 주문이 보이면 연락처도 보인다. 덮어써도 같은 값이라 재시도에 안전하다
        CONTACTS.put_item(Item={**order_key(order_id), "phone": req["phone"], "expiresAt": order["expiresAt"]})
    order = _save_and_start(order)
    IDEMPOTENCY.update_item(Key=idem_key, UpdateExpression="SET #s = :s", ExpressionAttributeNames={"#s": "state"},
                            ExpressionAttributeValues={":s": "STARTED"})

    print(dumps({"msg": "order accepted", "orderId": order_id, "totalAmount": total,
                 "phone": mask_phone(req["phone"]), "duplicate": duplicate}))
    return response(200 if duplicate else 202, {"orderId": order_id, "status": order["status"],
                                                "totalAmount": int(order["totalAmount"]), "duplicate": duplicate})
