"""Lambda 함수들이 함께 쓰는 테이블 핸들, 응답 헬퍼, 테스트 플래그 처리."""
import decimal
import json
import os

import boto3

dynamodb = boto3.resource("dynamodb")
client = boto3.client("dynamodb")

ORDERS = dynamodb.Table(os.environ.get("ORDERS_TABLE", "orders"))
INVENTORY = dynamodb.Table(os.environ.get("INVENTORY_TABLE", "inventory"))
PAYMENTS = dynamodb.Table(os.environ.get("PAYMENTS_TABLE", "payments"))
IDEMPOTENCY = dynamodb.Table(os.environ.get("IDEMPOTENCY_TABLE", "idempotency"))
NOTIFICATIONS = dynamodb.Table(os.environ.get("NOTIFICATIONS_TABLE", "notifications"))


class _Encoder(json.JSONEncoder):
    def default(self, o):
        if isinstance(o, decimal.Decimal):
            return int(o) if o == o.to_integral_value() else float(o)
        return super().default(o)


def dumps(obj):
    return json.dumps(obj, cls=_Encoder, ensure_ascii=False)


def response(status, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json", "Access-Control-Allow-Origin": "*"},
        "body": dumps(body),
    }


def order_key(order_id):
    return {"pk": f"ORDER#{order_id}"}


def menu_key(truck_id, menu_id):
    return {"pk": f"TRUCK#{truck_id}", "sk": f"MENU#{menu_id}"}


def reservation_key(truck_id, order_id):
    return {"pk": f"TRUCK#{truck_id}", "sk": f"RESERVATION#{order_id}"}


def flag(event, name):
    # 검증용 장애 주입 플래그. 주문 생성 시 testFlags로 넣은 값이 Saga 입력에 그대로 실려 온다.
    return (event.get("testFlags") or {}).get(name)


def is_conditional_failure(err):
    return err.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException"
