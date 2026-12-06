#!/usr/bin/env python3
"""배포된 서비스로 Saga·이벤트·보안 검증 시나리오(T-1 ~ T-15)를 실행한다.

사용법: python3 tests/run_scenarios.py <CloudFrontUrl> [--direct <ApiUrl>] [--accounts 파일] [시나리오 ID ...]

- 모든 요청은 CloudFront(/api)로 보낸다. --direct에는 스택 출력 ApiUrl을 주며, T-10이 직접 호출해 403을 확인한다.
- 로그인 정보는 scripts/seed.py가 만든 계정 파일(기본 ~/.config/foodtruck/demo-accounts.txt)에서 읽고,
  Cognito 설정은 <CloudFrontUrl>/config.json에서 읽는다.
- 주문은 검증용 고객(testers 그룹)으로 하고 testFlags.mockPg로 모의 PG를 쓴다. 메뉴 준비와 상태 변경은 운영자 계정으로 한다.
표준 라이브러리만 쓴다. 결과는 tests/results/ 아래 JSON으로도 저장한다.
"""
import argparse
import datetime
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from ws_client import WsClient  # noqa: E402

_args = argparse.ArgumentParser(usage=__doc__)
_args.add_argument("cdn_url")
_args.add_argument("--direct", default=None)
_args.add_argument("--accounts", default=str(Path.home() / ".config" / "foodtruck" / "demo-accounts.txt"))
_args.add_argument("only", nargs="*")
ARGS = _args.parse_args()
CDN = ARGS.cdn_url.rstrip("/")
API = CDN + "/api"
DIRECT = ARGS.direct.rstrip("/") + "/api" if ARGS.direct else None
ONLY = set(ARGS.only)
TRUCK = f"truck-{uuid.uuid4().hex[:6]}"
TERMINAL = {"CONFIRMED", "CANCELLED", "COOKING", "READY", "COMPLETED"}
KST = datetime.timezone(datetime.timedelta(hours=9))


def http(method, url, body=None, headers=None):
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read() or b"{}"
            status = r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read() or b"{}", e.code
    try:
        return status, json.loads(raw)
    except json.JSONDecodeError:  # CloudFront·API Gateway 오류 페이지는 JSON이 아닐 수 있다
        return status, {"raw": raw[:200].decode(errors="replace")}


# ── 로그인 ─────────────────────────────────────────────
CONFIG = http("GET", f"{CDN}/config.json")[1]


def load_accounts(path):
    accounts = {}
    for line in Path(path).read_text().splitlines():
        parts = line.split()
        if len(parts) == 3 and not line.startswith("#"):
            accounts[parts[0]] = (parts[1], parts[2])
    return accounts


def login(email, password):
    url = f"https://cognito-idp.{CONFIG['region']}.amazonaws.com/"
    req = urllib.request.Request(url, method="POST", data=json.dumps({
        "AuthFlow": "USER_PASSWORD_AUTH", "ClientId": CONFIG["userPoolClientId"],
        "AuthParameters": {"USERNAME": email, "PASSWORD": password},
    }).encode(), headers={"Content-Type": "application/x-amz-json-1.1",
                          "X-Amz-Target": "AWSCognitoIdentityProviderService.InitiateAuth"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read())["AuthenticationResult"]["IdToken"]


ACCOUNTS = load_accounts(ARGS.accounts)
TOKENS = {role: login(*cred) for role, cred in ACCOUNTS.items()}
TESTER, ADMIN, CUSTOMER = TOKENS["tester"], TOKENS["admin"], TOKENS["customer"]


def call(method, path, body=None, headers=None, token=TESTER, base=None):
    h = dict(headers or {})
    if token:
        h["Authorization"] = token
    return http(method, (base or API) + path, body, h)


# ── 도우미 ─────────────────────────────────────────────
PRICE = 5000


def set_stock(menu, stock, price=PRICE, truck=None):
    status, body = call("PUT", f"/trucks/{truck or TRUCK}/menus/{menu}", {"name": menu, "stock": stock, "price": price},
                        token=ADMIN)
    assert status == 200, (status, body)


def stock(menu, truck=None):
    # 메뉴 조회는 CloudFront가 몇 초 캐시하므로, 캐시 키인 v를 매번 바꿔 원본 재고를 읽는다
    return call("GET", f"/trucks/{truck or TRUCK}/menus/{menu}?v={uuid.uuid4().hex}", token=None)[1]["stock"]


def order(menu, qty=1, flags=None, key=None, phone=None, truck=None, token=TESTER, allow_sold_out=False):
    body = {"truckId": truck or TRUCK, "items": [{"menuId": menu, "qty": qty}],
            "testFlags": {"mockPg": True, "paymentTimeoutSeconds": 60, **(flags or {})}}
    if phone:
        body["phone"] = phone
    status, resp = call("POST", "/orders", body, {"Idempotency-Key": key or str(uuid.uuid4())}, token=token)
    if allow_sold_out and status == 409 and resp.get("code") == "SOLD_OUT":
        return None  # 품절 사전 확인에서 바로 거절됐다(주문이 만들어지지 않음)
    assert status in (200, 201), (status, resp)
    return resp["orderId"]


def get(order_id, token=TESTER):
    return call("GET", f"/orders/{order_id}", token=token)[1]


def wait(order_id, pred, timeout=90):
    end = time.time() + timeout
    while time.time() < end:
        info = get(order_id)
        if "order" in info and pred(info["order"]):
            return info
        time.sleep(1)
    return get(order_id)


def awaiting_payment(o):
    return o["status"] == "AWAITING_PAYMENT" or o["status"] in TERMINAL


def settled(o):
    return o["status"] in TERMINAL


def pay(order_id, result="success", amount=None, code="PAY_PROCESS_CANCELED"):
    """PG 결제창 결과 콜백을 흉내 낸다. amount를 주지 않으면 주문 금액을 그대로 보고한다."""
    if result != "success":
        return call("POST", f"/orders/{order_id}/payment", {"result": "fail", "code": code, "message": "검증용 실패"})
    if amount is None:
        amount = get(order_id)["order"]["totalAmount"]
    return call("POST", f"/orders/{order_id}/payment",
                {"result": "success", "amount": amount, "paymentKey": f"mock-{uuid.uuid4().hex[:12]}"})


def set_status(order_id, status, token=ADMIN):
    return call("PATCH", f"/orders/{order_id}/status", {"status": status}, token=token)


def notified(info):
    return {n["status"]: n["delivered"] for n in info["notifications"]}


def wait_notifications(order_id, expected, timeout=30):
    end = time.time() + timeout
    info = get(order_id)
    while time.time() < end and set(expected) - set(notified(info)):
        time.sleep(1)
        info = get(order_id)
    return info


def cancelled_with(info, code):
    return info["order"]["status"] == "CANCELLED" and info["order"].get("cancelReason") == code


RESULTS = []


def check(tid, title, conditions, detail):
    ok = all(conditions.values())
    RESULTS.append({"id": tid, "title": title, "pass": ok, "checks": conditions, "detail": detail})
    mark = "PASS" if ok else "FAIL"
    print(f"[{mark}] {tid} {title}")
    for name, value in conditions.items():
        print(f"        {'o' if value else 'x'} {name}")


# ── 시나리오 ───────────────────────────────────────────
def t1():
    set_stock("tteokbokki", 5, price=4500)
    oid = order("tteokbokki", qty=2, phone="010-1234-5678")
    wait(oid, awaiting_payment)
    pay(oid)
    info = wait(oid, settled)
    confirmed = info["order"]
    for s in ("COOKING", "READY", "COMPLETED"):
        set_status(oid, s)
    info = wait_notifications(oid, ["CONFIRMED", "COOKING", "READY", "COMPLETED"])
    n = notified(info)
    item = (info["order"].get("items") or [{}])[0]
    check("T-1", "정상 주문", {
        "주문 CONFIRMED 후 사업자 상태 변경까지 완료": info["order"]["status"] == "COMPLETED",
        "확정 때 픽업 번호 부여": isinstance(confirmed.get("pickupNumber"), int) and confirmed["pickupNumber"] >= 1,
        "재고 5 → 3": stock("tteokbokki") == 3,
        "서버가 계산한 금액 9000원(4500 × 2)": info["order"].get("totalAmount") == 9000,
        "주문 항목에 주문 시점 name·unitPrice 저장": item.get("name") == "tteokbokki" and item.get("unitPrice") == 4500,
        "결제 승인 1건, 금액 9000원": (info["payment"] or {}).get("status") == "APPROVED" and info["payment"].get("amount") == 9000,
        "조회 응답의 전화번호는 마스킹됨": (info.get("contact") or {}).get("phone") == "010****5678",
        "주문 항목(이벤트로 나가는 NewImage)에 phone 없음": "phone" not in info["order"],
        "상태마다 알림 정확히 1번(CONFIRMED·COOKING·READY·COMPLETED)": all(n.get(s) == 1 for s in ("CONFIRMED", "COOKING", "READY", "COMPLETED")),
        "중복 알림 없음": all(x["duplicatesIgnored"] == 0 for x in info["notifications"]),
    }, {"orderId": oid, "notifications": info["notifications"]})


def t2():
    set_stock("hotdog", 1)
    with ThreadPoolExecutor(10) as ex:
        results = list(ex.map(lambda _: order("hotdog", allow_sold_out=True), range(10)))
    ids = [i for i in results if i]
    rejected = len(results) - len(ids)
    infos = [wait(i, awaiting_payment) for i in ids]
    winners = [i for i, info in zip(ids, infos) if info["order"]["status"] == "AWAITING_PAYMENT"]
    cancelled = [info for info in infos if info["order"]["status"] == "CANCELLED"]
    if winners:
        pay(winners[0])
        wait(winners[0], settled)
    check("T-2", "재고 1개에 10명 동시 주문", {
        "결제 단계까지 간 주문 정확히 1건": len(winners) == 1,
        "나머지 9건은 409 SOLD_OUT 거절 또는 SOLD_OUT 취소": rejected + len(cancelled) == 9
            and all(c["order"].get("cancelReason") == "SOLD_OUT" for c in cancelled),
        "재고가 음수가 아닌 0": stock("hotdog") == 0,
        "승자 주문 CONFIRMED": bool(winners) and get(winners[0])["order"]["status"] == "CONFIRMED",
    }, {"winners": winners, "rejected409": rejected, "cancelReasons": [c["order"].get("cancelReason") for c in cancelled]})


def t3():
    set_stock("taco", 3)
    oid = order("taco", flags={"pgApprove": "fail"})
    wait(oid, awaiting_payment)
    pay(oid)
    info = wait(oid, settled)
    check("T-3", "PG 결제 승인 실패", {
        "주문 CANCELLED (PAYMENT_FAILED)": cancelled_with(info, "PAYMENT_FAILED"),
        "재고 원상 복구(3)": stock("taco") == 3,
        "예약 기록 정리됨": info["reservationHeld"] is False,
        "결제 기록 없음": info["payment"] is None,
    }, {"orderId": oid})


def t3b():
    set_stock("churros", 2)
    oid = order("churros")
    wait(oid, awaiting_payment)
    pay(oid, "fail")
    info = wait(oid, settled)
    check("T-3b", "고객이 결제창에서 결제 취소", {
        "주문 CANCELLED (PAYMENT_CANCELED)": cancelled_with(info, "PAYMENT_CANCELED"),
        "재고 원상 복구(2)": stock("churros") == 2,
    }, {"orderId": oid})


def t4():
    set_stock("kebab", 2)
    oid = order("kebab")
    wait(oid, awaiting_payment)
    print("        (결제 대기 시간 초과를 기다리는 중, 약 60초)")
    info = wait(oid, settled, timeout=150)
    late = pay(oid)[0]
    check("T-4", "결제 시간 초과", {
        "주문 CANCELLED (PAYMENT_TIMEOUT)": cancelled_with(info, "PAYMENT_TIMEOUT"),
        "재고 원상 복구(2)": stock("kebab") == 2,
        "시간 초과 후 늦은 결제 요청 거절(409)": late == 409,
    }, {"orderId": oid})


def t5():
    set_stock("waffle", 5)
    key = str(uuid.uuid4())
    with ThreadPoolExecutor(3) as ex:
        ids = list(ex.map(lambda _: order("waffle", key=key), range(3)))
    # 응답을 받은 직후 바로 조회해도 404가 나지 않아야 한다(주문 저장 뒤에만 응답한다)
    lookups = [call("GET", f"/orders/{i}")[0] for i in ids]
    oid = ids[0]
    wait(oid, awaiting_payment)
    pay(oid)
    wait(oid, settled)
    check("T-5", "같은 멱등 키로 동시 요청 3회", {
        "주문 ID 1개로 수렴": len(set(ids)) == 1,
        "응답 직후 조회가 모두 200": all(c == 200 for c in lookups),
        "재고 1개만 차감(5 → 4)": stock("waffle") == 4,
        "결제 1건": (get(oid)["payment"] or {}).get("status") == "APPROVED",
    }, {"orderIds": ids, "lookups": lookups})


def t6():
    set_stock("burger", 2)
    oid = order("burger", flags={"confirm": "fail"})
    wait(oid, awaiting_payment)
    pay(oid)
    info = wait(oid, settled)
    check("T-6", "결제 성공 후 주문 확정 실패", {
        "주문 CANCELLED (CONFIRM_FAILED)": cancelled_with(info, "CONFIRM_FAILED"),
        "결제 REFUNDED": (info["payment"] or {}).get("status") == "REFUNDED",
        "재고 원상 복구(2)": stock("burger") == 2,
    }, {"orderId": oid})


def t7():
    set_stock("corndog", 2)
    oid = order("corndog", flags={"notify": "fail"})
    wait(oid, awaiting_payment)
    pay(oid)
    info = wait(oid, settled)
    time.sleep(5)
    info = get(oid)
    check("T-7", "알림 Lambda 코드 오류", {
        "알림이 실패해도 주문은 CONFIRMED": info["order"]["status"] == "CONFIRMED",
        "알림 기록 없음(실패)": info["notifications"] == [],
    }, {"orderId": oid, "note": "재시도 2회(약 3분) 후 NotifyFailureQueue 적재 여부는 배포 후 큐에서 따로 확인한다"})


def t8():
    set_stock("dumpling", 2)
    oid = order("dumpling", flags={"confirm": "fail", "refund": "fail"})
    wait(oid, awaiting_payment)
    pay(oid)
    info = wait(oid, settled, timeout=120)
    check("T-8", "확정 실패 + 환불 API도 계속 실패", {
        "주문 CANCELLED (CONFIRM_FAILED)": cancelled_with(info, "CONFIRM_FAILED"),
        "결제는 APPROVED로 남음(수동 환불 대상)": (info["payment"] or {}).get("status") == "APPROVED",
        "재고 원상 복구(2)": stock("dumpling") == 2,
    }, {"orderId": oid, "note": "ManualRefundQueue 메시지는 배포 후 큐에서 따로 확인한다"})


def t9():
    set_stock("skewer", 3)
    oid = order("skewer", flags={"failAfterReserveOnce": True})
    wait(oid, awaiting_payment)
    after_reserve = stock("skewer")
    pay(oid)
    info = wait(oid, settled)
    check("T-9", "재고 예약 직후 시간 초과로 재시도", {
        "재시도해도 재고 1개만 차감(3 → 2)": after_reserve == 2,
        "주문 CONFIRMED": info["order"]["status"] == "CONFIRMED",
    }, {"orderId": oid})


def t10():
    if not DIRECT:
        check("T-10", "API Gateway 직접 호출 차단", {"--direct <ApiUrl>을 줘서 실행": False}, {})
        return
    set_stock("ramen", 3)
    # 유효한 로그인 토큰이 있어도 CloudFront를 거치지 않으면(API 키 없음) 막혀야 한다
    direct_get = call("GET", f"/trucks/{TRUCK}/menus/ramen", base=DIRECT)[0]
    direct_post = call("POST", "/orders", {"truckId": TRUCK, "items": [{"menuId": "ramen", "qty": 1}]},
                       {"Idempotency-Key": str(uuid.uuid4())}, base=DIRECT)[0]
    direct_put = call("PUT", f"/trucks/{TRUCK}/menus/ramen", {"name": "ramen", "stock": 999, "price": 1}, token=ADMIN,
                      base=DIRECT)[0]
    via_cdn = call("GET", f"/trucks/{TRUCK}/menus/ramen?v={uuid.uuid4().hex}", token=None)[0]
    check("T-10", "API Gateway 직접 호출 차단", {
        "직접 GET 메뉴 403": direct_get == 403,
        "직접 POST 주문 403": direct_post == 403,
        "직접 PUT 재고 변경 403(운영자 토큰이어도)": direct_put == 403,
        "재고가 바뀌지 않음(3)": stock("ramen") == 3,
        "CloudFront 경유 조회는 200": via_cdn == 200,
    }, {"direct": [direct_get, direct_post, direct_put], "cdn": via_cdn})


def t11():
    set_stock("sundae", 2, price=4000)
    oid = order("sundae")
    wait(oid, awaiting_payment)
    pay(oid, amount=100)  # PG 결제창에서 금액을 낮춰 결제했다고 보고한 상황
    info = wait(oid, settled)
    check("T-11", "결제 금액 위변조(콜백 amount 100원, 주문 4000원)", {
        "주문 CANCELLED (AMOUNT_MISMATCH)": cancelled_with(info, "AMOUNT_MISMATCH"),
        "결제 승인 기록 없음": info["payment"] is None,
        "재고 원상 복구(2)": stock("sundae") == 2,
        "예약 기록 정리됨": info["reservationHeld"] is False,
    }, {"orderId": oid})


def t12():
    set_stock("gimbap", 3)
    body = {"truckId": TRUCK, "items": [{"menuId": "gimbap", "qty": 1}]}
    no_token = call("POST", "/orders", body, {"Idempotency-Key": str(uuid.uuid4())}, token=None)[0]
    bad_token = call("POST", "/orders", body, {"Idempotency-Key": str(uuid.uuid4())}, token="not-a-jwt")[0]
    my_orders = call("GET", "/me/orders", token=None)[0]
    public_trucks = call("GET", "/trucks", token=None)[0]
    check("T-12", "로그인 없이 호출", {
        "토큰 없이 주문 401": no_token == 401,
        "잘못된 토큰으로 주문 401": bad_token == 401,
        "토큰 없이 내 주문 401": my_orders == 401,
        "트럭 목록은 공개(200)": public_trucks == 200,
        "재고 그대로(3)": stock("gimbap") == 3,
    }, {"codes": [no_token, bad_token, my_orders, public_trucks]})


def t13():
    set_stock("odeng", 3)
    oid = order("odeng")
    wait(oid, awaiting_payment)
    other_customer = call("GET", f"/orders/{oid}", token=CUSTOMER)[0]
    other_pay = call("POST", f"/orders/{oid}/payment", {"result": "success", "amount": PRICE, "paymentKey": "x"},
                     token=CUSTOMER)[0]
    owner_role = next(r for r in TOKENS if r.startswith("owner:"))
    other_owner = call("GET", f"/orders/{oid}", token=TOKENS[owner_role])[0]
    owner_put = call("PUT", f"/trucks/{TRUCK}/menus/odeng", {"name": "odeng", "stock": 0, "price": 1},
                     token=TOKENS[owner_role])[0]
    customer_stats = call("GET", "/admin/stats", token=CUSTOMER)[0]
    mine = call("GET", "/me/orders")[1]
    pay(oid)
    wait(oid, settled)
    check("T-13", "남의 주문·남의 트럭 접근", {
        "다른 고객이 주문 조회 403": other_customer == 403,
        "다른 고객이 결제 콜백 403": other_pay == 403,
        "다른 트럭 사업자가 주문 조회 403": other_owner == 403,
        "다른 트럭 사업자가 메뉴 수정 403": owner_put == 403,
        "고객이 운영 통계 조회 403": customer_stats == 403,
        "내 주문 목록에 이 주문이 있음": any(o.get("orderId") == oid for o in mine.get("orders", [])),
    }, {"orderId": oid, "codes": [other_customer, other_pay, other_owner, owner_put, customer_stats]})


def t14():
    if not CONFIG.get("wsUrl"):
        check("T-14", "WebSocket 실시간 알림", {"config.json에 wsUrl 있음": False}, {})
        return
    truck = "truck-hotdog"  # 시드된 사업자가 있는 트럭이어야 사업자 알림을 받는다
    owner = TOKENS.get(f"owner:{truck}")
    rejected = WsClient(f"{CONFIG['wsUrl']}?token=bad").status
    customer_ws = WsClient(f"{CONFIG['wsUrl']}?token={TESTER}")
    owner_ws = WsClient(f"{CONFIG['wsUrl']}?token={owner}")
    time.sleep(1)
    oid = order("lemonade", truck=truck)
    wait(oid, awaiting_payment)
    pay(oid)
    wait(oid, settled)
    status_msg = customer_ws.wait_for(lambda m: m.get("type") == "ORDER_STATUS" and m.get("orderId") == oid
                                      and m.get("status") == "CONFIRMED")
    new_order = owner_ws.wait_for(lambda m: m.get("type") == "NEW_ORDER" and (m.get("order") or {}).get("orderId") == oid)
    customer_ws.close()
    owner_ws.close()
    check("T-14", "WebSocket 실시간 알림", {
        "잘못된 토큰 연결 거부": rejected != 101,
        "고객·사업자 연결 성공": customer_ws.status == 101 and owner_ws.status == 101,
        "고객이 CONFIRMED 상태 메시지 수신(픽업 번호 포함)": bool(status_msg) and bool(status_msg.get("pickupNumber")),
        "사업자가 NEW_ORDER 수신": bool(new_order),
    }, {"orderId": oid, "customerMessages": customer_ws.messages[-5:], "ownerMessages": owner_ws.messages[-3:]})


def t15():
    # 다른 시나리오의 확정 주문이 섞이지 않게 통계 전용 트럭을 쓴다
    truck = f"{TRUCK}-stats"
    set_stock("bungeoppang", 5, price=3000, truck=truck)
    oid = order("bungeoppang", qty=2, truck=truck)
    wait(oid, awaiting_payment)
    pay(oid)
    wait(oid, settled)
    today = datetime.datetime.now(KST).strftime("%Y-%m-%d")
    print("        (Firehose 버퍼 비우기와 Athena 조회를 기다리는 중, 최대 약 4분)")
    found, body, status = None, {}, 0
    end = time.time() + 240
    while time.time() < end and not found:
        time.sleep(20)
        status, body = call("GET", f"/admin/stats?date={today}&includeTest=true", token=ADMIN)
        found = next((t for t in body.get("byTruck", []) if t.get("truckId") == truck), None)
    default_view = call("GET", f"/admin/stats?date={today}", token=ADMIN)[1]
    check("T-15", "운영 통계(EventBridge → Firehose → S3 → Athena)", {
        "운영자 통계 조회 200": status == 200,
        "기본 통계에는 시험 주문이 빠짐": not any(t.get("truckId") == truck for t in default_view.get("byTruck", [])),
        "이 트럭 매출 6000원 집계": bool(found) and found.get("revenue") == 6000 and found.get("orders") == 1,
        "시간대별 집계 있음": bool(body.get("byHour")),
    }, {"orderId": oid, "byTruck": body.get("byTruck"), "status": status})


SCENARIOS = {"T-1": t1, "T-2": t2, "T-3": t3, "T-3b": t3b, "T-4": t4, "T-5": t5, "T-6": t6, "T-7": t7, "T-8": t8, "T-9": t9,
             "T-10": t10, "T-11": t11, "T-12": t12, "T-13": t13, "T-14": t14, "T-15": t15}

if __name__ == "__main__":
    print(f"API: {API}\n테스트용 푸드트럭: {TRUCK}\n")
    for tid, fn in SCENARIOS.items():
        if ONLY and tid not in ONLY:
            continue
        try:
            fn()
        except Exception as e:  # 한 시나리오 오류가 나머지 실행을 막지 않게 한다
            check(tid, "실행 오류", {"예외 없이 실행": False}, {"error": repr(e)})
    out = Path(__file__).parent / "results"
    out.mkdir(exist_ok=True)
    path = out / f"scenarios-{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps({"api": API, "truck": TRUCK, "results": RESULTS}, ensure_ascii=False, indent=2))
    passed = sum(r["pass"] for r in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 통과 · 결과 저장: {path}")
