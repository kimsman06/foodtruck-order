"""GET /api/admin/live?date=YYYY-MM-DD: 운영자 실시간 현황(오늘 KST 기본). 운영자 화면이 5초마다 읽는다.

응답: {"date","updatedAt","totals":{"orders","confirmed","cancelled","revenue"},
       "byTruck":[{"truckId","name","orders","confirmed","cancelled","revenue","soldOutMenus"}]}
- 숫자는 live_aggregate가 올린 카운터(트럭별 조각)를 날짜 파티션 Query 한 번으로 읽어 더한다. 시험 주문도 포함한다.
- updatedAt: 마지막 집계 갱신 시각(epoch ms). 그날 집계가 없으면 응답 시각.
- soldOutMenus: 품절(stock<=0) 메뉴 이름 목록. 예약으로 품절될 때는 재고 이벤트가 따로 없어 읽을 때 재고 테이블에서 구한다.
  트럭이 몇 대뿐이라 트럭당 Query 한 번이면 된다. 주문이 아직 없는 트럭(예: 시연 시작 전 truck-demo)도 0으로 보인다.
- Athena 통계(/api/admin/stats)와 달리 몇 초 안에 반영된다. 대신 결제 완료 매출만이 아니라 진행 중 주문 수도 보인다.
"""
import datetime
import os
import re
import time

import boto3
from boto3.dynamodb.conditions import Key

from common import INVENTORY, caller, error, is_admin, response

LIVE = boto3.resource("dynamodb").Table(os.environ.get("LIVE_TABLE", "live"))
KST = datetime.timezone(datetime.timedelta(hours=9))
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
FIELDS = ("orders", "confirmed", "cancelled", "revenue")


def _parse_date(raw):
    if not raw:
        return datetime.datetime.now(KST).date()
    if not DATE_RE.match(raw):
        return None
    try:
        return datetime.date.fromisoformat(raw)
    except ValueError:
        return None


def _query_all(table, **kw):
    items, start = [], None
    while True:
        page = table.query(**kw, **({"ExclusiveStartKey": start} if start else {}))
        items += page["Items"]
        start = page.get("LastEvaluatedKey")
        if not start:
            return items


def _counters(day):
    """트럭별 합계와 마지막 갱신 시각(ms, 없으면 None)."""
    by_truck, updated = {}, None
    for item in _query_all(LIVE, KeyConditionExpression=Key("pk").eq(f"DAY#{day}")):
        truck_id = item.get("truckId") or item["sk"].split("#")[1]
        row = by_truck.setdefault(truck_id, dict.fromkeys(FIELDS, 0))
        for f in FIELDS:
            row[f] += int(item.get(f, 0))
        if item.get("updatedAt") is not None:
            updated = max(updated or 0, int(item["updatedAt"]))
    return by_truck, updated


def _trucks():
    return {i["truckId"]: i.get("name", i["truckId"])
            for i in _query_all(INVENTORY, KeyConditionExpression=Key("pk").eq("TRUCKS")) if i.get("truckId")}


def _sold_out(truck_id):
    menus = _query_all(INVENTORY, KeyConditionExpression=Key("pk").eq(f"TRUCK#{truck_id}") & Key("sk").begins_with("MENU#"))
    return sorted(m.get("name") or m["sk"].split("#", 1)[1] for m in menus if int(m.get("stock", 0)) <= 0)


def handler(event, _ctx):
    if not is_admin(caller(event)):
        return error(403, "FORBIDDEN", "운영자만 실시간 현황을 볼 수 있다")
    day = _parse_date(((event.get("queryStringParameters") or {}).get("date") or "").strip())
    if day is None:
        return error(400, "BAD_REQUEST", "date는 YYYY-MM-DD 형식이어야 한다")

    counters, updated = _counters(day.isoformat())
    names = _trucks()
    by_truck = []
    for truck_id in sorted(set(names) | set(counters)):
        row = counters.get(truck_id) or dict.fromkeys(FIELDS, 0)
        by_truck.append({"truckId": truck_id, "name": names.get(truck_id, truck_id), **row,
                         "soldOutMenus": _sold_out(truck_id)})
    by_truck.sort(key=lambda r: (-r["orders"], r["truckId"]))
    totals = {f: sum(r[f] for r in by_truck) for f in FIELDS}

    res = response(200, {"date": day.isoformat(), "updatedAt": updated or int(time.time() * 1000),
                         "totals": totals, "byTruck": by_truck})
    res["headers"]["Cache-Control"] = "no-store"
    return res
