#!/usr/bin/env python3
"""배포된 주문 API로 Saga·이벤트 처리 검증 시나리오(T-1 ~ T-11)를 실행한다.

사용법: python3 tests/run_scenarios.py <CloudFrontUrl> [--direct <ApiUrl>] [시나리오 ID ...]
모든 요청은 CloudFront로 보낸다. --direct에는 스택 출력 ApiUrl을 주며, T-10이 이 주소로 직접 호출해 403을 확인한다.
표준 라이브러리만 쓴다. 결과는 tests/results/ 아래 JSON으로도 저장한다.
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

_args = argparse.ArgumentParser(usage=__doc__)
_args.add_argument("cdn_url")
_args.add_argument("--direct", default=None)
_args.add_argument("only", nargs="*")
ARGS = _args.parse_args()
API = ARGS.cdn_url.rstrip("/")
DIRECT = ARGS.direct.rstrip("/") if ARGS.direct else None
ONLY = set(ARGS.only)
TRUCK = f"truck-{uuid.uuid4().hex[:6]}"
TERMINAL = {"CONFIRMED", "CANCELLED", "COOKING", "READY", "COMPLETED"}


def call(method, path, body=None, headers=None, base=None):
    req = urllib.request.Request((base or API) + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raw = e.read() or b"{}"
        try:
            return e.code, json.loads(raw)
        except json.JSONDecodeError:  # CloudFront·API Gateway 오류 페이지는 JSON이 아닐 수 있다
            return e.code, {"raw": raw[:200].decode(errors="replace")}


PRICE = 5000


def set_stock(menu, stock, price=PRICE):
    status, body = call("PUT", f"/trucks/{TRUCK}/menus/{menu}", {"stock": stock, "price": price})
    assert status == 200, (status, body)


def stock(menu):
    # 메뉴 조회는 CloudFront가 몇 초 캐시하므로, 캐시 키인 v를 매번 바꿔 원본 재고를 읽는다
    return call("GET", f"/trucks/{TRUCK}/menus/{menu}?v={uuid.uuid4().hex}")[1]["stock"]


def order(menu, qty=1, flags=None, key=None, phone=None):
    body = {"truckId": TRUCK, "items": [{"menuId": menu, "qty": qty}], "testFlags": flags or {}}
    if phone:
        body["phone"] = phone
    status, resp = call("POST", "/orders", body, {"Idempotency-Key": key or str(uuid.uuid4())})
    assert status in (200, 202), (status, resp)
    return resp["orderId"]


def get(order_id):
    return call("GET", f"/orders/{order_id}")[1]


def wait(order_id, pred, timeout=90):
    end = time.time() + timeout
    while time.time() < end:
        info = get(order_id)
        if "order" in info and pred(info["order"]):
            return info
        time.sleep(1)
    return get(order_id)


def awaiting_payment(o):
    return o.get("stage") == "AWAITING_PAYMENT" or o["status"] in TERMINAL


def settled(o):
    return o["status"] in TERMINAL


def pay(order_id, result="success", amount=None):
    """PG 결제창 결과 콜백을 흉내 낸다. amount를 주지 않으면 주문 금액을 그대로 보고한다."""
    if result != "success":
        return call("POST", f"/orders/{order_id}/payment", {"result": result})
    if amount is None:
        amount = get(order_id)["order"]["totalAmount"]
    return call("POST", f"/orders/{order_id}/payment",
                {"result": "success", "amount": amount, "paymentKey": f"mock-{uuid.uuid4().hex[:12]}"})


def notified(info):
    return {n["status"]: n["delivered"] for n in info["notifications"]}


def wait_notifications(order_id, expected, timeout=30):
    end = time.time() + timeout
    info = get(order_id)
    while time.time() < end and set(expected) - set(notified(info)):
        time.sleep(1)
        info = get(order_id)
    return info


RESULTS = []


def check(tid, title, conditions, detail):
    ok = all(conditions.values())
    RESULTS.append({"id": tid, "title": title, "pass": ok, "checks": conditions, "detail": detail})
    mark = "PASS" if ok else "FAIL"
    print(f"[{mark}] {tid} {title}")
    for name, value in conditions.items():
        print(f"        {'o' if value else 'x'} {name}")


def t1():
    set_stock("tteokbokki", 5, price=4500)
    oid = order("tteokbokki", qty=2, phone="010-1234-5678")
    wait(oid, awaiting_payment)
    pay(oid)
    info = wait(oid, settled)
    for s in ("COOKING", "READY", "COMPLETED"):
        call("PATCH", f"/orders/{oid}/status", {"status": s})
    info = wait_notifications(oid, ["CONFIRMED", "COOKING", "READY", "COMPLETED"])
    n = notified(info)
    check("T-1", "정상 주문", {
        "주문 CONFIRMED 후 사업자 상태 변경까지 완료": info["order"]["status"] == "COMPLETED",
        "재고 5 → 3": stock("tteokbokki") == 3,
        "서버가 계산한 금액 9000원(4500 × 2)": info["order"].get("totalAmount") == 9000,
        "결제 승인 1건, 금액 9000원": (info["payment"] or {}).get("status") == "APPROVED" and info["payment"].get("amount") == 9000,
        "조회 응답의 전화번호는 마스킹됨": (info.get("contact") or {}).get("phone") == "010****5678",
        "주문 항목(이벤트로 나가는 NewImage)에 phone 없음": "phone" not in info["order"],
        "상태마다 알림 정확히 1번(CONFIRMED·COOKING·READY·COMPLETED)": all(n.get(s) == 1 for s in ("CONFIRMED", "COOKING", "READY", "COMPLETED")),
        "중복 알림 없음": all(x["duplicatesIgnored"] == 0 for x in info["notifications"]),
    }, {"orderId": oid, "notifications": info["notifications"]})


def t2():
    set_stock("hotdog", 1)
    with ThreadPoolExecutor(10) as ex:
        ids = list(ex.map(lambda _: order("hotdog"), range(10)))
    infos = [wait(i, awaiting_payment) for i in ids]
    winners = [i for i, info in zip(ids, infos) if info["order"].get("stage") == "AWAITING_PAYMENT"]
    cancelled = [info for info in infos if info["order"]["status"] == "CANCELLED"]
    if winners:
        pay(winners[0])
        wait(winners[0], settled)
    check("T-2", "재고 1개에 10명 동시 주문", {
        "결제 단계까지 간 주문 정확히 1건": len(winners) == 1,
        "나머지 9건 품절로 취소": len(cancelled) == 9 and all(c["order"].get("cancelReason") == "OutOfStock" for c in cancelled),
        "재고가 음수가 아닌 0": stock("hotdog") == 0,
        "승자 주문 CONFIRMED": bool(winners) and get(winners[0])["order"]["status"] == "CONFIRMED",
    }, {"winners": winners, "cancelReasons": [c["order"].get("cancelReason") for c in cancelled]})


def t3():
    set_stock("taco", 3)
    oid = order("taco", flags={"pgApprove": "fail"})
    wait(oid, awaiting_payment)
    pay(oid)
    info = wait(oid, settled)
    check("T-3", "PG 결제 승인 실패", {
        "주문 CANCELLED (사유 PaymentDeclined)": info["order"]["status"] == "CANCELLED" and info["order"].get("cancelReason") == "PaymentDeclined",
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
        "주문 CANCELLED (사유 PaymentFailed)": info["order"]["status"] == "CANCELLED" and info["order"].get("cancelReason") == "PaymentFailed",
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
        "주문 CANCELLED (사유 States.Timeout)": info["order"]["status"] == "CANCELLED" and info["order"].get("cancelReason") == "States.Timeout",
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
        "주문 CANCELLED (사유 ConfirmFailed)": info["order"]["status"] == "CANCELLED" and info["order"].get("cancelReason") == "ConfirmFailed",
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
        "주문 CANCELLED": info["order"]["status"] == "CANCELLED",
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
    direct_get = call("GET", f"/trucks/{TRUCK}/menus/ramen", base=DIRECT)[0]
    direct_post = call("POST", "/orders", {"truckId": TRUCK, "items": [{"menuId": "ramen", "qty": 1}]},
                       {"Idempotency-Key": str(uuid.uuid4())}, base=DIRECT)[0]
    direct_put = call("PUT", f"/trucks/{TRUCK}/menus/ramen", {"stock": 999, "price": 1}, base=DIRECT)[0]
    via_cdn = call("GET", f"/trucks/{TRUCK}/menus/ramen?v={uuid.uuid4().hex}")[0]
    check("T-10", "API Gateway 직접 호출 차단", {
        "직접 GET 메뉴 403": direct_get == 403,
        "직접 POST 주문 403": direct_post == 403,
        "직접 PUT 재고 변경 403": direct_put == 403,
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
        "주문 CANCELLED (사유 AmountMismatch)": info["order"]["status"] == "CANCELLED" and info["order"].get("cancelReason") == "AmountMismatch",
        "결제 승인 기록 없음": info["payment"] is None,
        "재고 원상 복구(2)": stock("sundae") == 2,
        "예약 기록 정리됨": info["reservationHeld"] is False,
    }, {"orderId": oid})


SCENARIOS = {"T-1": t1, "T-2": t2, "T-3": t3, "T-3b": t3b, "T-4": t4, "T-5": t5, "T-6": t6, "T-7": t7, "T-8": t8, "T-9": t9,
             "T-10": t10, "T-11": t11}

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
