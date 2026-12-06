"""Lambda 함수들이 함께 쓰는 테이블 핸들, 응답 헬퍼, 테스트 플래그 처리."""
import decimal
import json
import os
import re
import time

import boto3

dynamodb = boto3.resource("dynamodb")
client = boto3.client("dynamodb")

ORDERS = dynamodb.Table(os.environ.get("ORDERS_TABLE", "orders"))
INVENTORY = dynamodb.Table(os.environ.get("INVENTORY_TABLE", "inventory"))
PAYMENTS = dynamodb.Table(os.environ.get("PAYMENTS_TABLE", "payments"))
IDEMPOTENCY = dynamodb.Table(os.environ.get("IDEMPOTENCY_TABLE", "idempotency"))
NOTIFICATIONS = dynamodb.Table(os.environ.get("NOTIFICATIONS_TABLE", "notifications"))
# 전화번호는 스트림이 없는 이 테이블에만 둔다. 주문 테이블에 넣으면 Streams → 이벤트 버스(→ 통계 S3)로 흘러간다
CONTACTS = dynamodb.Table(os.environ.get("CONTACTS_TABLE", "contacts"))

# 주문·결제·알림 기록은 이 기간이 지나면 DynamoDB TTL로 지워진다
RETENTION_DAYS = int(os.environ.get("RETENTION_DAYS", "30"))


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


def expires_at(now=None):
    return int(now or time.time()) + RETENTION_DAYS * 86400


def normalize_phone(raw):
    """하이픈·공백을 뺀 국내 전화번호(0으로 시작하는 9~11자리)를 돌려준다. 형식이 틀리면 None."""
    digits = re.sub(r"[\s-]", "", str(raw))
    return digits if re.fullmatch(r"0\d{8,10}", digits) else None


def mask_phone(phone):
    # 로그와 응답에는 앞 3자리와 끝 4자리만 남긴다
    if not phone:
        return None
    return phone[:3] + "*" * (len(phone) - 7) + phone[-4:]


# ── API 공통: 오류 형식과 호출자 정보 ─────────────────────────────

def error(status, code, message, **extra):
    """오류 응답 형식은 {"code", "message"}로 통일한다(PLAN.md)."""
    return response(status, {"code": code, "message": message, **extra})


def _groups(raw):
    # REST Cognito 권한 부여자는 cognito:groups를 "a,b" 또는 "[a b]" 같은 문자열로 넘긴다
    if isinstance(raw, list):
        return {str(g) for g in raw}
    return {g for g in re.split(r"[\s,\[\]]+", str(raw or "")) if g}


def caller(event):
    """Cognito 권한 부여자가 검증한 ID 토큰 클레임. 인증 없는 요청이면 None.

    반환: {"sub", "email", "groups": set, "truckId"}
    """
    claims = ((event.get("requestContext") or {}).get("authorizer") or {}).get("claims") or {}
    if not claims.get("sub"):
        return None
    return {
        "sub": claims["sub"],
        "email": claims.get("email"),
        "groups": _groups(claims.get("cognito:groups")),
        "truckId": claims.get("custom:truckId"),
    }


def is_admin(who):
    return bool(who) and "admins" in who["groups"]


def owns_truck(who, truck_id):
    """사업자는 자기 트럭(custom:truckId)만, 운영자는 모든 트럭을 다룰 수 있다."""
    return is_admin(who) or (bool(who) and "owners" in who["groups"] and who.get("truckId") == truck_id)


def can_use_test_flags(who):
    # testFlags(장애 주입·모의 PG)는 검증용 계정(testers 그룹)만 쓸 수 있다. 일반 고객이 보내면 무시한다
    return bool(who) and bool({"testers", "admins"} & who["groups"])
