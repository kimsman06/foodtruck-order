"""POST /orders: 멱등 키를 선점한 뒤 주문을 PENDING으로 저장하고 주문 Saga를 시작한다."""
import json
import os
import time
import uuid

import boto3
from botocore.exceptions import ClientError

from common import IDEMPOTENCY, ORDERS, is_conditional_failure, response

sfn = boto3.client("stepfunctions")
STATE_MACHINE_ARN = os.environ["STATE_MACHINE_ARN"]


def _header(event, name):
    headers = event.get("headers") or {}
    return next((v for k, v in headers.items() if k.lower() == name.lower()), None)


def handler(event, _ctx):
    try:
        body = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError:
        return response(400, {"message": "본문이 JSON 형식이 아니다"})

    key = _header(event, "Idempotency-Key")
    items = body.get("items") or []
    if not key or not body.get("truckId") or not items:
        return response(400, {"message": "Idempotency-Key 헤더, truckId, items가 필요하다"})
    if any(int(i.get("qty", 0)) <= 0 or not i.get("menuId") for i in items):
        return response(400, {"message": "items의 menuId와 qty(1 이상)를 확인한다"})

    order_id = str(uuid.uuid4())
    # 조회 후 판단하면 동시 요청이 모두 '없음'을 볼 수 있으므로, 조건부 쓰기로 키를 먼저 선점한다
    try:
        IDEMPOTENCY.put_item(
            Item={"pk": f"IDEMP#{key}", "orderId": order_id, "ttl": int(time.time()) + 86400},
            ConditionExpression="attribute_not_exists(pk)",
        )
    except ClientError as err:
        if not is_conditional_failure(err):
            raise
        existing = IDEMPOTENCY.get_item(Key={"pk": f"IDEMP#{key}"}, ConsistentRead=True)["Item"]
        return response(200, {"orderId": existing["orderId"], "duplicate": True})

    items = [{"menuId": i["menuId"], "qty": int(i["qty"])} for i in items]
    saga_input = {
        "orderId": order_id,
        "eventId": body.get("eventId", "festival-demo"),
        "truckId": body["truckId"],
        "items": items,
        "testFlags": body.get("testFlags") or {},
    }
    ORDERS.put_item(Item={
        **{"pk": f"ORDER#{order_id}"},
        **saga_input,
        "status": "PENDING",
        "stage": "RESERVING",
        "createdAt": int(time.time() * 1000),
    })
    # 실행 이름을 주문 ID로 지정해 같은 주문으로 Saga가 두 번 시작되지 않게 한다
    sfn.start_execution(stateMachineArn=STATE_MACHINE_ARN, name=order_id, input=json.dumps(saga_input))
    return response(202, {"orderId": order_id, "status": "PENDING"})
