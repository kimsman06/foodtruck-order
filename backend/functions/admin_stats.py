"""GET /api/admin/stats?date=YYYY-MM-DD: Athena로 트럭별·시간대별 매출(결제 완료 기준)을 집계한다.

- 날짜는 한국 시간(KST) 기준이고, 없으면 오늘(KST)이다.
- 결제 완료(CONFIRMED) 이벤트를 주문 1건으로 센다. EventBridge는 같은 이벤트를 두 번 보낼 수 있어 orderId로 중복을 없앤다.
  확정 뒤 보상으로 취소(CANCELLED)된 주문은 환불된 것이므로 매출에서 뺀다.
- 사용자 입력(date)은 정규식과 날짜 파싱으로 검증한 뒤 Athena ExecutionParameters로만 넘긴다(SQL 문자열에 이어 붙이지 않는다).
- API Gateway 통합 한도(29초) 안에서 최대 20초 기다리고, 넘으면 쿼리를 멈추고 503 STATS_TIMEOUT을 돌려준다.
"""
import datetime
import os
import re
import time

import boto3

from common import caller, error, is_admin, response

athena = boto3.client("athena")

WORKGROUP = os.environ.get("ATHENA_WORKGROUP", "primary")
DATABASE = os.environ.get("GLUE_DATABASE", "foodtruck_analytics")
TABLE = os.environ.get("GLUE_TABLE", "order_events")
WAIT_SECONDS = float(os.environ.get("STATS_WAIT_SECONDS", "20"))

KST = datetime.timezone(datetime.timedelta(hours=9))  # 한국은 일광 절약 시간이 없어 고정 오프셋으로 충분하다
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_IDENT_RE = re.compile(r"^[a-z0-9_]+$")
# 시연 트럭 ID는 SQL 매개변수 리터럴로 넣으므로 따옴표·공백이 없는 형식만 허용한다
DEMO_TRUCK_ID = os.environ.get("DEMO_TRUCK_ID", "truck-demo")
if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", DEMO_TRUCK_ID):
    raise RuntimeError("DEMO_TRUCK_ID 형식이 잘못되었다")

# dt 파티션은 Firehose 도착 시각(KST) 기준이다. 23시 59분 결제 이벤트는 버퍼 때문에 다음 날 dt에 쓰일 수 있어
# 그날과 다음 날 파티션을 함께 읽고, 실제 날짜는 이벤트 시각(KST)으로 다시 거른다.
# 검증 스크립트 주문(istest='true')은 기본으로 빼고, includeTest=true일 때만 넣는다(T-15).
# 단 부하 시연 트럭(DEMO_TRUCK_ID)의 주문은 모의 PG라도 항상 넣는다(시연 화면에 숫자가 올라가야 한다)
# 물음표 순서: 1) 그날 dt 2) 다음 날 dt 3) 시험 주문 포함 여부 4) 시연 트럭 ID 5) 그날 날짜
_SQL = """
WITH ev AS (
  SELECT orderid, truckid, status,
         TRY_CAST(totalamount AS bigint) AS amount,
         try(from_iso8601_timestamp(eventtime)) AT TIME ZONE 'Asia/Seoul' AS kst
  FROM "{db}"."{table}"
  WHERE dt IN (?, ?) AND status IN ('CONFIRMED', 'CANCELLED') AND (? OR coalesce(istest, '') <> 'true' OR truckid = ?)
),
paid AS (
  SELECT orderid, arbitrary(truckid) AS truckid, max(amount) AS amount, min(kst) AS kst
  FROM ev WHERE status = 'CONFIRMED' GROUP BY orderid
),
cancelled AS (
  SELECT DISTINCT orderid FROM ev WHERE status = 'CANCELLED'
),
day AS (
  SELECT p.truckid, hour(p.kst) AS hr, coalesce(p.amount, 0) AS amount
  FROM paid p LEFT JOIN cancelled c ON p.orderid = c.orderid
  WHERE c.orderid IS NULL AND date(p.kst) = CAST(? AS date)
)
SELECT grouping(truckid, hr) AS g, truckid, hr, count(*) AS orders, sum(amount) AS revenue
FROM day
GROUP BY GROUPING SETS ((truckid), (hr))
"""


def _parse_date(raw):
    """검증된 KST 날짜(date)를 돌려준다. 형식이 틀리면 None."""
    if raw is None or raw == "":
        return datetime.datetime.now(KST).date()
    if not DATE_RE.match(raw):
        return None
    try:
        return datetime.date.fromisoformat(raw)
    except ValueError:
        return None


def _literal(day):
    # ExecutionParameters 값은 SQL 리터럴 형식이어야 한다. day는 date 객체라 따옴표·주입 문자가 들어갈 수 없다
    return f"'{day.isoformat()}'"


def _run(day, deadline, include_test=False):
    """쿼리를 실행해 결과 행(헤더 제외)을 돌려준다. 시간이 넘으면 None."""
    if not (_IDENT_RE.match(DATABASE) and _IDENT_RE.match(TABLE)):
        raise RuntimeError("GLUE_DATABASE/GLUE_TABLE 환경 변수 형식이 잘못되었다")
    qid = athena.start_query_execution(
        QueryString=_SQL.format(db=DATABASE, table=TABLE),
        WorkGroup=WORKGROUP,
        QueryExecutionContext={"Database": DATABASE},
        ExecutionParameters=[_literal(day), _literal(day + datetime.timedelta(days=1)),
                             "true" if include_test else "false", f"'{DEMO_TRUCK_ID}'", _literal(day)],
    )["QueryExecutionId"]

    delay = 0.3
    while True:
        status = athena.get_query_execution(QueryExecutionId=qid)["QueryExecution"]["Status"]
        state = status["State"]
        if state == "SUCCEEDED":
            break
        if state in ("FAILED", "CANCELLED"):
            raise RuntimeError(f"Athena 쿼리 {state}: {status.get('StateChangeReason', '')}")
        if time.monotonic() + delay > deadline:
            try:
                athena.stop_query_execution(QueryExecutionId=qid)
            except Exception as exc:  # noqa: BLE001 - 멈추기 실패는 응답에 영향을 주지 않는다
                print(f"쿼리 중지 실패 {qid}: {exc}")
            return None
        time.sleep(delay)
        delay = min(delay * 1.5, 1.0)

    rows = []
    for page in athena.get_paginator("get_query_results").paginate(QueryExecutionId=qid):
        for row in page["ResultSet"]["Rows"]:
            rows.append([c.get("VarCharValue") for c in row["Data"]])
    return rows[1:]  # 첫 행은 열 이름


def _aggregate(rows):
    by_truck, hours = [], {h: {"hour": h, "orders": 0, "revenue": 0} for h in range(24)}
    for g, truck_id, hr, orders, revenue in rows:
        orders, revenue = int(orders or 0), int(revenue or 0)
        if g == "1":  # (truckid) 묶음: hr가 빠진 행
            by_truck.append({"truckId": truck_id, "orders": orders, "revenue": revenue})
        elif g == "2" and hr is not None:  # (hr) 묶음
            hours[int(hr)] = {"hour": int(hr), "orders": orders, "revenue": revenue}
    by_truck.sort(key=lambda t: (-t["revenue"], t["truckId"] or ""))
    return by_truck, [hours[h] for h in range(24)]


def handler(event, _ctx):
    started = time.monotonic()
    if not is_admin(caller(event)):
        return error(403, "FORBIDDEN", "운영자만 통계를 볼 수 있다")

    raw = ((event.get("queryStringParameters") or {}).get("date") or "").strip()
    day = _parse_date(raw)
    if day is None:
        return error(400, "BAD_REQUEST", "date는 YYYY-MM-DD 형식이어야 한다")

    try:
        include_test = ((event.get("queryStringParameters") or {}).get("includeTest") or "").lower() == "true"
        rows = _run(day, started + WAIT_SECONDS, include_test)
    except Exception as exc:  # noqa: BLE001
        print(f"통계 쿼리 실패: {exc}")
        return error(500, "STATS_FAILED", "통계를 계산하지 못했다")
    if rows is None:
        return error(503, "STATS_TIMEOUT", "통계 계산이 오래 걸린다. 잠시 뒤 다시 시도한다")

    by_truck, by_hour = _aggregate(rows)
    return response(200, {"date": day.isoformat(), "byTruck": by_truck, "byHour": by_hour})
