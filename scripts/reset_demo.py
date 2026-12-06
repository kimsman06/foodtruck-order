#!/usr/bin/env python3
"""부하 시연 전에 시험 데이터를 정리한다. 기본은 건수만 보여 주는 dry-run이다.

사용법(저장소 루트에서):
    infra/.venv/bin/python scripts/reset_demo.py                 # dry-run: 지울 것과 남길 것의 건수만 출력
    infra/.venv/bin/python scripts/reset_demo.py --apply         # 스택 이름을 직접 입력해야 실제로 지운다
    infra/.venv/bin/python scripts/reset_demo.py --apply --yes   # 스크립트용(입력 없이 실행)

- 대상은 FoodtruckOrderSaga 스택의 리소스(CloudFormation이 알려 주는 물리 ID)뿐이다. 그 밖의 것은 건드리지 않는다.
- 지우는 것: Orders, Payments, Idempotency, Notifications, Contacts, 실시간 연결 테이블, 실시간 집계 테이블(있으면)의 모든 항목.
  Inventory에서는 예약(RESERVATION#), 픽업 카운터(PICKUP#), 시험 플래그(FLAG#), seed.TRUCKS에 없는 시험 트럭의 목록·메뉴.
  분석 버킷의 events/, errors/, athena-results/, archive/ 아래 객체(버킷은 남긴다).
- 남기는 것: seed.TRUCKS 트럭과 메뉴(지운 뒤 seed의 재고 채우기로 다시 채운다), Cognito 사용자(건드리지 않는다).
- 항목 내용은 출력하지 않는다. 건수와 키 접두사만 보여 준다.
"""
import argparse
import re
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import seed  # noqa: E402  트럭·메뉴 목록과 재고 채우기를 그대로 쓴다

import boto3  # noqa: E402

DEFAULT_STACK = "FoodtruckOrderSaga"
TABLE_TYPES = ("AWS::DynamoDB::GlobalTable", "AWS::DynamoDB::Table")
S3_PREFIXES = ("events/", "errors/", "athena-results/", "archive/")

# 논리 ID(CDK 경로) → 역할. 모두 지우는 테이블과 Inventory만 다룬다. 맞는 것이 없는 테이블은 건드리지 않는다
WIPE_PATTERNS = [
    ("Orders", re.compile(r"^DataOrders")),
    ("Payments", re.compile(r"^DataPayments")),
    ("Idempotency", re.compile(r"^DataIdempotency")),
    ("Notifications", re.compile(r"^DataNotifications")),
    ("Contacts", re.compile(r"^DataContacts")),
    ("Connections", re.compile(r"^RealtimeConnections")),
    ("LiveAggregate", re.compile(r"(Live|Aggregat)", re.IGNORECASE)),
]
INVENTORY_PATTERN = re.compile(r"^DataInventory")
ANALYTICS_BUCKET_PATTERN = re.compile(r"^AnalyticsAnalyticsBucket")


def mask(text):
    """출력에 12자리 계정 ID가 섞이지 않게 가린다."""
    return re.sub(r"\d{12}", "************", str(text))


def say(text=""):
    print(mask(text), flush=True)


def key_prefix(value):
    """키 값에서 '#' 앞부분만 남긴다(주문 ID, 사용자 sub 같은 식별자는 출력하지 않는다)."""
    return value.split("#", 1)[0] + "#" if "#" in value else "(접두사 없음)"


# ── 스택 리소스 찾기 ────────────────────────────────────────────────────────

def stack_resources(session, stack):
    cfn = session.client("cloudformation")
    found = []
    for page in cfn.get_paginator("list_stack_resources").paginate(StackName=stack):
        found += page["StackResourceSummaries"]
    return found


def discover(session, stack):
    resources = stack_resources(session, stack)
    tables = [r for r in resources if r["ResourceType"] in TABLE_TYPES and r.get("PhysicalResourceId")]
    buckets = [r for r in resources if r["ResourceType"] == "AWS::S3::Bucket" and r.get("PhysicalResourceId")]
    owned = {r["PhysicalResourceId"] for r in tables + buckets}

    wipe, inventory, ignored = [], None, []
    for r in tables:
        logical, physical = r["LogicalResourceId"], r["PhysicalResourceId"]
        if INVENTORY_PATTERN.search(logical):
            inventory = physical
            continue
        role = next((name for name, pat in WIPE_PATTERNS if pat.search(logical)), None)
        (wipe.append((role, physical)) if role else ignored.append(logical))

    bucket = next((b["PhysicalResourceId"] for b in buckets if ANALYTICS_BUCKET_PATTERN.search(b["LogicalResourceId"])), None)

    # 스택 출력의 Inventory 이름과 리소스가 다르면 멈춘다(엉뚱한 테이블을 다시 채우지 않게)
    outputs = seed.stack_outputs(session, stack)
    if inventory is None or outputs.get("InventoryTableName") != inventory:
        raise RuntimeError("Inventory 테이블을 스택 리소스와 출력에서 똑같이 찾지 못했다")
    for _, physical in wipe:
        assert physical in owned
    if bucket is not None:
        assert bucket in owned
    return {"wipe": wipe, "inventory": inventory, "bucket": bucket, "ignored": ignored,
            "owned": owned, "stateMachine": outputs.get("StateMachineArn")}


# ── DynamoDB ───────────────────────────────────────────────────────────────

def key_names(ddb, table):
    schema = ddb.describe_table(TableName=table)["Table"]["KeySchema"]
    return [k["AttributeName"] for k in schema]


def scan_keys(ddb, table, names):
    """키 속성만 읽는다(내용은 가져오지 않는다)."""
    attr_names = {f"#k{i}": n for i, n in enumerate(names)}
    kwargs = {"TableName": table, "ProjectionExpression": ", ".join(attr_names), "ExpressionAttributeNames": attr_names}
    for page in ddb.get_paginator("scan").paginate(**kwargs):
        yield from page["Items"]


def text(key, name):
    value = key.get(name, {})
    return value.get("S") or value.get("N") or ""


def batch_delete(ddb, table, keys, owned):
    if table not in owned:
        raise RuntimeError("스택 리소스가 아닌 테이블은 지우지 않는다")
    deleted = 0
    for i in range(0, len(keys), 25):
        pending = {table: [{"DeleteRequest": {"Key": k}} for k in keys[i:i + 25]]}
        for attempt in range(8):
            resp = ddb.batch_write_item(RequestItems=pending)
            pending = resp.get("UnprocessedItems") or {}
            if not pending:
                break
            time.sleep(min(0.1 * 2 ** attempt, 5))
        else:
            raise RuntimeError(f"{table}: 처리되지 않은 삭제가 남았다({len(pending.get(table, []))}건)")
        deleted += len(keys[i:i + 25])
    return deleted


def plan_wipe(ddb, table):
    names = key_names(ddb, table)
    keys = list(scan_keys(ddb, table, names))
    prefixes = Counter(key_prefix(text(k, names[0])) for k in keys)
    return {"delete": keys, "keep": 0, "deleteBy": prefixes, "keepBy": Counter()}


def plan_inventory(ddb, table, seeded):
    names = key_names(ddb, table)
    if names[:2] != ["pk", "sk"]:
        raise RuntimeError("Inventory 키 구성이 예상(pk, sk)과 다르다")
    delete, delete_by, keep_by = [], Counter(), Counter()
    for k in scan_keys(ddb, table, names):
        pk, sk = text(k, "pk"), text(k, "sk")
        reason = None
        if pk.startswith("FLAG#") or sk.startswith("FLAG#"):
            reason = "FLAG#(시험 플래그)"
        elif sk.startswith("RESERVATION#"):
            reason = "RESERVATION#(예약)"
        elif sk.startswith("PICKUP#"):
            reason = "PICKUP#(픽업 카운터)"
        elif pk == "TRUCKS" and sk.startswith("TRUCK#") and sk[len("TRUCK#"):] not in seeded:
            reason = "TRUCKS/TRUCK#(시험 트럭 목록)"
        elif pk.startswith("TRUCK#") and pk[len("TRUCK#"):] not in seeded:
            reason = f"TRUCK#/{key_prefix(sk)}(시험 트럭)"
        if reason:
            delete.append(k)
            delete_by[reason] += 1
        elif pk == "TRUCKS":
            keep_by["TRUCKS/TRUCK#(시연 트럭)"] += 1
        elif pk.startswith("TRUCK#"):
            keep_by[f"TRUCK#/{key_prefix(sk)}(시연 트럭)"] += 1
        else:
            keep_by[f"{key_prefix(pk)}(알 수 없음, 남김)"] += 1
    return {"delete": delete, "keep": sum(keep_by.values()), "deleteBy": delete_by, "keepBy": keep_by}


# ── S3 ─────────────────────────────────────────────────────────────────────

def plan_bucket(s3, bucket):
    by_prefix = {p: [] for p in S3_PREFIXES}
    kept = Counter()
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket):
        for obj in page.get("Contents", []):
            prefix = next((p for p in S3_PREFIXES if obj["Key"].startswith(p)), None)
            if prefix:
                by_prefix[prefix].append(obj["Key"])
            else:
                kept[obj["Key"].split("/", 1)[0] + "/" if "/" in obj["Key"] else "(루트)"] += 1
    versioning = s3.get_bucket_versioning(Bucket=bucket).get("Status", "Disabled")
    return {"byPrefix": by_prefix, "kept": kept, "versioning": versioning}


def delete_objects(s3, bucket, keys, owned):
    if bucket not in owned:
        raise RuntimeError("스택 리소스가 아닌 버킷은 지우지 않는다")
    for i in range(0, len(keys), 1000):
        chunk = keys[i:i + 1000]
        resp = s3.delete_objects(Bucket=bucket, Delete={"Objects": [{"Key": k} for k in chunk], "Quiet": True})
        if resp.get("Errors"):
            raise RuntimeError(f"S3 삭제 오류 {len(resp['Errors'])}건(첫 코드: {resp['Errors'][0].get('Code')})")
    return len(keys)


# ── 실행 ───────────────────────────────────────────────────────────────────

def running_executions(session, arn):
    if not arn:
        return 0
    sfn = session.client("stepfunctions")
    count = 0
    for page in sfn.get_paginator("list_executions").paginate(stateMachineArn=arn, statusFilter="RUNNING"):
        count += len(page["executions"])
    return count


def confirm(stack, yes):
    if yes:
        return True
    if not sys.stdin.isatty():
        say("입력을 받을 수 없다. 스크립트에서 쓰려면 --yes를 붙인다.")
        return False
    answer = input(f"정말 지우려면 스택 이름({stack})을 그대로 입력: ").strip()
    return answer == stack


def main():
    parser = argparse.ArgumentParser(description="부하 시연 전 시험 데이터 정리(기본 dry-run)")
    parser.add_argument("--stack", default=DEFAULT_STACK)
    parser.add_argument("--apply", action="store_true", help="실제로 지운다(스택 이름 입력 필요)")
    parser.add_argument("--yes", action="store_true", help="--apply에서 스택 이름 입력을 건너뛴다")
    parser.add_argument("--keep-connections", action="store_true", help="실시간 연결 테이블은 지우지 않는다")
    parser.add_argument("--keep-analytics", action="store_true",
                        help="분석 버킷(S3 통계 이벤트·Athena 결과)은 지우지 않는다(보고서용 통계 화면을 남길 때)")
    parser.add_argument("--allow-running", action="store_true", help="실행 중인 Saga가 있어도 --apply를 진행한다")
    args = parser.parse_args()

    session = boto3.Session(profile_name=seed.PROFILE, region_name=seed.REGION)
    ddb, s3 = session.client("dynamodb"), session.client("s3")
    found = discover(session, args.stack)
    seeded = {t["truckId"] for t in seed.TRUCKS}
    wipe = [(r, t) for r, t in found["wipe"] if not (args.keep_connections and r == "Connections")]

    say(f"== {'적용' if args.apply else 'DRY-RUN'}: 스택 {args.stack} ==")
    say(f"남길 시연 트럭: {', '.join(sorted(seeded))}")
    if found["ignored"]:
        say(f"역할을 모르는 스택 테이블(건드리지 않음): {', '.join(found['ignored'])}")
    if not any(r == "LiveAggregate" for r, _ in found["wipe"]):
        say("실시간 집계 테이블: 스택에 없음")

    plans = [(role, table, plan_wipe(ddb, table)) for role, table in wipe]
    plans.append(("Inventory", found["inventory"], plan_inventory(ddb, found["inventory"], seeded)))
    for role, table, plan in plans:
        say(f"[DynamoDB] {role} ({table}): 삭제 {len(plan['delete'])}, 유지 {plan['keep']}")
        for label, n in sorted(plan["deleteBy"].items()):
            say(f"    - 삭제 {label}: {n}")
        for label, n in sorted(plan["keepBy"].items()):
            say(f"    = 유지 {label}: {n}")

    bucket_plan = None
    if found["bucket"] and not args.keep_analytics:
        bucket_plan = plan_bucket(s3, found["bucket"])
        say(f"[S3] 분석 버킷 ({found['bucket']}), 버전 관리: {bucket_plan['versioning']}")
        for prefix, keys in bucket_plan["byPrefix"].items():
            say(f"    - 삭제 {prefix}: {len(keys)}")
        for prefix, n in sorted(bucket_plan["kept"].items()):
            say(f"    = 유지 {prefix}: {n}")
        if bucket_plan["versioning"] == "Enabled":
            say("    주의: 버전 관리가 켜져 있어 이전 버전은 남는다")
    else:
        say("[S3] 분석 버킷: --keep-analytics로 건너뜀" if args.keep_analytics else "[S3] 분석 버킷: 스택에 없음")

    running = running_executions(session, found["stateMachine"])
    say(f"[Step Functions] 실행 중인 Saga: {running}")

    total_items = sum(len(p["delete"]) for _, _, p in plans)
    total_objects = sum(len(k) for k in bucket_plan["byPrefix"].values()) if bucket_plan else 0
    if not args.apply:
        say(f"== 요약(dry-run): 항목 {total_items}개, 객체 {total_objects}개를 지울 예정. 변경 없음. --apply로 실행 ==")
        return 0

    if running and not args.allow_running:
        say("실행 중인 Saga가 있어 멈춘다(끝난 뒤 다시 하거나 --allow-running).")
        return 2
    if not confirm(args.stack, args.yes):
        say("스택 이름이 맞지 않아 아무것도 지우지 않았다.")
        return 2

    summary = {}
    for role, table, plan in plans:
        summary[role] = batch_delete(ddb, table, plan["delete"], found["owned"])
        say(f"[DynamoDB] {role}: {summary[role]}건 삭제")
    if bucket_plan:
        for prefix, keys in bucket_plan["byPrefix"].items():
            n = delete_objects(s3, found["bucket"], keys, found["owned"])
            say(f"[S3] {prefix}: {n}개 삭제")
    seed.seed_trucks(session, found["inventory"], reset_stock=True)
    say(f"[Inventory] 시연 트럭 {len(seed.TRUCKS)}대의 목록과 메뉴 재고를 다시 채웠다")
    say(f"== 요약: 항목 {sum(summary.values())}개, 객체 {total_objects}개 삭제 완료 ==")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        say("중단했다.")
        sys.exit(130)
    except Exception as err:  # noqa: BLE001  어떤 오류든 0이 아닌 코드로 끝낸다
        say(f"오류: {type(err).__name__}: {err}")
        sys.exit(1)
