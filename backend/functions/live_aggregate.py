"""EventBridge 규칙 대상: 주문 상태 변경으로 운영자 실시간 현황(설계 4.4 DynamoDB 집계) 카운터를 올린다.

세는 것(주문 생성일 KST 기준, 트럭별):
- orders: 주문이 처음 들어올 때(INSERT, 상태 PENDING)
- confirmed, revenue: CONFIRMED로 바뀔 때(revenue += totalAmount)
- cancelled: CANCELLED로 바뀔 때

확정 뒤 취소는 이 흐름에 없다. cancel_order는 PENDING·AWAITING_PAYMENT에서만 CANCELLED로 바꾸고(조건식),
결제 승인 뒤 확정이 실패하면 환불 후 취소되지만 그 주문은 CONFIRMED가 된 적이 없다. 그래서 매출을 되돌리는 경로는 두지 않는다.

중복 전달: EventBridge·Lambda 비동기 재시도로 같은 이벤트가 두 번 이상 올 수 있다. 표시 항목
SEEN#{orderId} / {종류}를 조건부로 넣는 것과 카운터 증가를 한 트랜잭션으로 묶어, 표시가 이미 있으면 아무것도 바꾸지 않는다.
둘이 원자적이라 중간에 실패해도 "표시만 남고 숫자는 안 오른" 상태가 생기지 않고, 그대로 재시도하면 된다.

쓰기 경합: 부하 시연 중에는 시연 트럭 카운터 하나에 초당 수십 건이 몰린다. 트랜잭션은 같은 항목을 동시에 건드리면
TransactionConflict로 취소되므로 카운터를 SHARDS개로 나눠(주문 ID 해시로 고른다) 경합을 줄이고, 그래도 나면 잠시 쉬고 다시 한다.
읽는 쪽(admin_live)은 같은 날짜 파티션을 한 번 Query해 조각을 더한다.

시험 주문(testFlags.mockPg)도 센다. 실시간 현황은 부하 시연용이라 부하 주문이 보여야 한다. 트럭별로 나뉘어 있어
화면은 truck-demo만 골라 볼 수 있다.
"""
import datetime
import hashlib
import os
import random
import time

import boto3
from boto3.dynamodb.types import TypeDeserializer
from botocore.exceptions import ClientError

LIVE_TABLE = os.environ.get("LIVE_TABLE", "live")
SHARDS = 8
SEEN_TTL_SECONDS = 3 * 86400  # EventBridge 재시도(최대 2시간)와 Lambda 비동기 재시도보다 충분히 길게
MAX_ATTEMPTS = 8
KST = datetime.timezone(datetime.timedelta(hours=9))

client = boto3.client("dynamodb")
_deserializer = TypeDeserializer()


def _plain(image):
    return {k: _deserializer.deserialize(v) for k, v in (image or {}).items()}


def kst_day(created_at_ms):
    return datetime.datetime.fromtimestamp(int(created_at_ms) / 1000, KST).date().isoformat()


def shard_of(order_id):
    return int(hashlib.sha256(order_id.encode()).hexdigest(), 16) % SHARDS


def changes(record):
    """스트림 레코드 → [(종류, 증가량 dict)]. 세지 않을 변경이면 빈 목록."""
    ddb = record.get("dynamodb") or {}
    new, old = _plain(ddb.get("NewImage")), _plain(ddb.get("OldImage"))
    status, before = new.get("status"), old.get("status")
    out = []
    if record.get("eventName") == "INSERT" and status:
        out.append(("CREATED", {"orders": 1}))
    if status == "CONFIRMED" and before != "CONFIRMED":
        out.append(("CONFIRMED", {"confirmed": 1, "revenue": int(new.get("totalAmount") or 0)}))
    if status == "CANCELLED" and before != "CANCELLED":
        out.append(("CANCELLED", {"cancelled": 1}))
    return out


def _is_duplicate(err):
    """트랜잭션 취소 사유가 표시 항목의 조건 실패(이미 센 이벤트)인지."""
    reasons = err.response.get("CancellationReasons") or []
    return bool(reasons) and reasons[0].get("Code") == "ConditionalCheckFailed"


def _is_conflict(err):
    code = err.response.get("Error", {}).get("Code")
    if code in ("TransactionConflictException", "TransactionInProgressException"):
        return True
    reasons = err.response.get("CancellationReasons") or []
    return code == "TransactionCanceledException" and any(r.get("Code") == "TransactionConflict" for r in reasons)


def apply(order_id, truck_id, day, kind, delta, now_ms):
    """한 번만 센다. 반환: True(셈), False(중복)."""
    names, values, parts = {"#u": "updatedAt", "#t": "truckId", "#d": "date"}, {}, []
    for i, (field, amount) in enumerate(sorted(delta.items())):
        names[f"#f{i}"] = field
        values[f":v{i}"] = {"N": str(amount)}
        parts.append(f"#f{i} :v{i}")
    values.update({":now": {"N": str(now_ms)}, ":truck": {"S": truck_id}, ":day": {"S": day}})
    items = [
        {"Put": {
            "TableName": LIVE_TABLE,
            "Item": {"pk": {"S": f"SEEN#{order_id}"}, "sk": {"S": kind},
                     "ttl": {"N": str(now_ms // 1000 + SEEN_TTL_SECONDS)}},
            "ConditionExpression": "attribute_not_exists(pk)",
        }},
        {"Update": {
            "TableName": LIVE_TABLE,
            "Key": {"pk": {"S": f"DAY#{day}"}, "sk": {"S": f"TRUCK#{truck_id}#{shard_of(order_id)}"}},
            "UpdateExpression": "ADD " + ", ".join(parts) + " SET #u = :now, #t = :truck, #d = :day",
            "ExpressionAttributeNames": names,
            "ExpressionAttributeValues": values,
        }},
    ]
    for attempt in range(MAX_ATTEMPTS):
        try:
            client.transact_write_items(TransactItems=items)
            return True
        except ClientError as err:
            if _is_duplicate(err):
                return False
            if not _is_conflict(err) or attempt == MAX_ATTEMPTS - 1:
                # 남은 실패는 던져 Lambda 비동기 재시도 → DLQ로 보낸다. 트랜잭션이라 재시도해도 두 번 세지 않는다
                raise
            time.sleep(random.uniform(0.02, 0.05) * (2 ** attempt))
    return False


def handler(event, _ctx):
    record = event.get("detail") or {}
    new = _plain((record.get("dynamodb") or {}).get("NewImage"))
    order_id, truck_id = new.get("orderId"), new.get("truckId")
    if not order_id or not truck_id:
        return {"counted": []}
    created = new.get("createdAt")
    # 주문 생성 날짜에 묶어야 23시 59분 주문이 0시 1분에 확정돼도 같은 날 숫자로 맞아떨어진다
    day = kst_day(created) if created is not None else datetime.datetime.now(KST).date().isoformat()
    now_ms = int(time.time() * 1000)
    counted = [kind for kind, delta in changes(record) if apply(order_id, truck_id, day, kind, delta, now_ms)]
    print(f"live orderId={order_id} truckId={truck_id} day={day} counted={counted}")
    return {"counted": counted}
