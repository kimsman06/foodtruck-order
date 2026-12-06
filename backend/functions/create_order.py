"""POST /api/orders: 메뉴 가격으로 금액을 계산하고, 멱등 키로 주문을 하나만 만든 뒤 주문 Saga를 시작한다.

멱등 키 처리 순서
1. 키를 CLAIMED 상태로 선점하고 주문 ID를 정한다(조건부 쓰기라 동시 요청 중 하나만 성공한다).
2. 주문 저장 → Saga 시작 → 키를 STARTED로 바꾼다.
같은 키로 다시 오면, STARTED면 기존 주문을 돌려주고 CLAIMED면 2단계를 이어서 한다.
주문 저장과 Saga 시작은 여러 번 해도 결과가 같으므로, 중간에 실패해도 '주문 없는 키'가 남지 않는다.
모든 응답은 주문이 저장된 뒤에 나가므로 받은 주문 ID로 바로 조회할 수 있다.
멱등 키는 고객(sub)별로 나눈다. 다른 사람의 키를 맞혀 그 주문 ID를 받아 가지 못하게 한다.
"""
import hashlib
import json
import os
import time
import uuid

import boto3
from botocore.exceptions import ClientError

from api_util import ApiError, customer_key, handle, header, json_body, require_caller
from common import (CONTACTS, IDEMPOTENCY, INVENTORY, ORDERS, caller, can_use_test_flags, dumps, expires_at,
                    is_conditional_failure, mask_phone, menu_key, normalize_phone, order_key, response)

sfn = boto3.client("stepfunctions")
STATE_MACHINE_ARN = os.environ["STATE_MACHINE_ARN"]
PAYMENT_TIMEOUT_SECONDS = int(os.environ.get("PAYMENT_TIMEOUT_SECONDS", "600"))
ORDERING_GROUPS = {"customers", "testers", "admins"}


def _bad(message):
    return ApiError(400, "BAD_REQUEST", message)


def _parse(body, who):
    truck_id = body.get("truckId")
    raw_items = body.get("items") or []
    if not truck_id or not isinstance(truck_id, str) or not isinstance(raw_items, list) or not raw_items:
        raise _bad("truckId와 items가 필요하다")

    # 같은 메뉴가 여러 줄로 오면 합친다(재고 트랜잭션에 같은 항목이 두 번 들어가면 실패한다)
    qty = {}
    for i in raw_items:
        try:
            menu_id, n = i["menuId"], int(i["qty"])
        except (KeyError, TypeError, ValueError):
            raise _bad("items의 menuId와 qty를 확인한다")
        if not menu_id or not isinstance(menu_id, str) or n <= 0:
            raise _bad("items의 menuId와 qty(1 이상)를 확인한다")
        qty[menu_id] = qty.get(menu_id, 0) + n

    phone = None
    if body.get("phone"):
        phone = normalize_phone(body["phone"])
        if not phone:
            raise _bad("phone 형식을 확인한다(예: 010-1234-5678)")

    flags = body.get("testFlags") or {}
    return {
        "customerId": who["sub"],
        "truckId": truck_id,
        "eventId": body.get("eventId", "festival-demo"),
        "qty": dict(sorted(qty.items())),
        "phone": phone,
        # 장애 주입·모의 PG는 검증용 계정만 쓸 수 있다. 일반 고객이 보내면 조용히 버린다
        "testFlags": flags if isinstance(flags, dict) and can_use_test_flags(who) else {},
    }


def _price(req):
    """클라이언트가 보낸 가격은 쓰지 않고 메뉴에 저장된 가격으로 합계를 낸다. 품절 메뉴 ID도 함께 돌려준다."""
    items, total, sold_out = [], 0, None
    for menu_id, n in req["qty"].items():
        menu = INVENTORY.get_item(Key=menu_key(req["truckId"], menu_id), ConsistentRead=True).get("Item")
        if not menu or menu.get("price") is None:
            raise ApiError(400, "UNKNOWN_MENU", f"없는 메뉴다: {menu_id}", menuId=menu_id)
        unit = int(menu["price"])
        items.append({"menuId": menu_id, "name": menu.get("name", menu_id), "qty": n, "unitPrice": unit})
        total += unit * n
        if sold_out is None and int(menu.get("stock", 0)) < n:
            sold_out = menu_id
    return items, total, sold_out


def _order_name(items):
    # 토스 orderName(최대 100자). 결제창과 주문 목록에 "떡볶이 외 1건"처럼 보인다
    first = items[0]["name"]
    name = first if len(items) == 1 else f"{first} 외 {len(items) - 1}건"
    return name[:100]


def _payment_timeout(order):
    # testFlags는 testers 계정 주문에만 저장된다. 검증 스크립트가 결제 시간 초과(T-4)를 빨리 보려고 짧게 줄인다
    flags = order.get("testFlags") or {}
    try:
        wanted = int(flags.get("paymentTimeoutSeconds", 0))
    except (TypeError, ValueError):
        wanted = 0
    return min(max(wanted, 10), 900) if wanted else PAYMENT_TIMEOUT_SECONDS


def _saga_input(order):
    # 저장된 주문에서 만들어, 같은 주문으로 몇 번을 시작해도 입력이 같게 한다. 전화번호는 넣지 않는다
    return json.dumps({
        "paymentTimeoutSeconds": _payment_timeout(order),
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


def _body(order, duplicate):
    return {"orderId": order["orderId"], "status": order["status"], "totalAmount": int(order["totalAmount"]),
            "orderName": order.get("orderName") or _order_name(order["items"]),
            "customerKey": customer_key(order["customerId"]), "duplicate": duplicate}


@handle
def handler(event, _ctx):
    who = require_caller(caller(event))
    if not ORDERING_GROUPS & who["groups"]:
        raise ApiError(403, "FORBIDDEN", "고객 계정만 주문할 수 있다")
    key = header(event, "Idempotency-Key")
    if not key or len(key) > 128:
        raise _bad("Idempotency-Key 헤더(128자 이하)가 필요하다")
    req = _parse(json_body(event), who)
    items, total, sold_out = _price(req)

    request_hash = hashlib.sha256(json.dumps(req, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    idem_key = {"pk": f"IDEMP#{who['sub']}#{key}"}
    # 품절 사전 확인은 화면에 빨리 알려 주려는 용도일 뿐이고, 최종 판정은 Saga의 재고 트랜잭션이 한다.
    # 이미 시작된 주문의 재요청에는 적용하지 않는다(그새 재고가 0이 돼도 같은 주문을 돌려줘야 한다)
    if sold_out:
        existing = IDEMPOTENCY.get_item(Key=idem_key, ConsistentRead=True).get("Item") or {}
        if existing.get("state") != "STARTED":
            raise ApiError(409, "SOLD_OUT", "품절된 메뉴가 있다", menuId=sold_out)

    order_id, duplicate = str(uuid.uuid4()), False  # uuid4(36자, 영숫자와 -)는 토스 orderId 규칙에 맞는다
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
            raise ApiError(422, "IDEMPOTENCY_KEY_REUSED", "같은 Idempotency-Key로 다른 주문 내용을 보냈다")
        order_id, duplicate = existing["orderId"], True
        if existing.get("state") == "STARTED":
            order = ORDERS.get_item(Key=order_key(order_id), ConsistentRead=True)["Item"]
            return response(200, _body(order, True))

    now = time.time()
    order = {
        **order_key(order_id),
        "orderId": order_id,
        "customerId": req["customerId"],
        "eventId": req["eventId"],
        "truckId": req["truckId"],
        "items": items,
        "totalAmount": total,
        "orderName": _order_name(items),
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
    return response(200 if duplicate else 201, _body(order, duplicate))
