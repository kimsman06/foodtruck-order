#!/usr/bin/env python3
"""부하 시연 시나리오 L-1 ~ L-5 (docs/PLAN.md '부하 시연').

사용법: python3 tests/load/run_load.py <CloudFrontUrl> [공통 옵션] <L-1|L-2|L-3|L-4|L-5> [시나리오 옵션]
자세한 실행 방법과 기대 결과는 tests/load/README.md.

- 주문은 testers 계정 + testFlags.mockPg(모의 PG)로 한다. 토스는 부르지 않는다.
- 메뉴 준비는 운영자(admin) 토큰으로 PUT /api/trucks/{truck}/menus/{menuId}.
- 모든 요청은 전역 상한(--max-rps, 기본 20)을 넘지 않고, 예상 요청이 100건을 넘으면 확인을 받는다(--yes).
- 결과 JSON은 docs/verification/load/<시나리오>-<시각>.json(--out으로 바꿈). 토큰·비밀번호는 남기지 않는다.
"""
import argparse
import random
import sys
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import (DEFAULT_ACCOUNTS, PAID_OK, TERMINAL, Checks, Ctx, confirm, log, now_iso,  # noqa: E402
                    percentiles, write_result)


def outcome(order):
    s = order.get("status")
    return f"{s}/{order['cancelReason']}" if s == "CANCELLED" and order.get("cancelReason") else s


def not_pending(o):
    return o["status"] != "PENDING"


def settled(o):
    return o["status"] in TERMINAL


class StockSampler(threading.Thread):
    """시나리오가 도는 동안 재고를 주기적으로 읽어 음수가 되는지 본다."""

    def __init__(self, ctx, menu, interval):
        super().__init__(daemon=True)
        self.ctx, self.menu, self.interval = ctx, menu, interval
        self.samples, self.t0 = [], time.monotonic()
        self.halt = threading.Event()

    def run(self):
        while not self.halt.is_set():
            s = self.ctx.stock(self.menu)
            self.samples.append([round(time.monotonic() - self.t0, 1), s])
            self.halt.wait(self.interval)

    def stop(self):
        self.halt.set()
        self.join(timeout=10)
        return self.samples


def burst(n, fn):
    """n개 스레드가 장벽에서 모였다가 한꺼번에 fn(i)을 부른다."""
    barrier = threading.Barrier(n)

    def run(i):
        try:
            barrier.wait(timeout=60)
        except threading.BrokenBarrierError:
            pass
        return fn(i)

    with ThreadPoolExecutor(n) as ex:
        return list(ex.map(run, range(n)))


# ── L-1 재고 경합 ──────────────────────────────────────
def l1(ctx):
    a = ctx.args
    n, s = a.orders, a.stock
    menu = a.menu or "l1-limited"
    confirm(a, 3 + n * 3 + s * 3 + 30, f"L-1 재고 {s}개에 동시 주문 {n}건")
    started = now_iso()
    ctx.set_menu(menu, "한정 메뉴(L-1)", s, a.price)
    initial = ctx.stock(menu)
    sampler = StockSampler(ctx, menu, a.sample_interval)
    sampler.start()

    t0 = time.monotonic()
    results = burst(n, lambda _: ctx.create_order(menu))
    t_burst = time.monotonic() - t0
    created = [r.body for r in results if r.status in (200, 201)]
    rejected = [r for r in results if r.status == 409 and r.code == "SOLD_OUT"]
    others = Counter(f"{r.status}:{r.code or r.kind}" for r in results
                     if r.status not in (200, 201) and not (r.status == 409 and r.code == "SOLD_OUT"))
    log(f"주문 {n}건 응답 {t_burst:.2f}초: 접수 {len(created)}, 409 SOLD_OUT {len(rejected)}, 기타 {dict(others)}")

    with ThreadPoolExecutor(min(16, max(1, len(created)))) as ex:
        infos = list(ex.map(lambda c: ctx.wait_order(c["orderId"], not_pending, timeout=90), created))
    phase = {c["orderId"]: (info or {}).get("order", {}) for c, info in zip(created, infos)}
    winners = [oid for oid, o in phase.items() if o.get("status") == "AWAITING_PAYMENT" or o.get("status") in PAID_OK]
    saga_sold_out = [oid for oid, o in phase.items() if o.get("status") == "CANCELLED" and o.get("cancelReason") == "SOLD_OUT"]
    t_classified = time.monotonic() - t0
    log(f"결제 단계 도달 {len(winners)}건, Saga SOLD_OUT 취소 {len(saga_sold_out)}건 → 승자 결제(모의 PG)")

    amounts = {c["orderId"]: c["totalAmount"] for c in created}

    def pay_and_settle(oid):
        r, tries = ctx.pay_when_ready(oid, amounts[oid])
        info = ctx.wait_order(oid, settled, timeout=90)
        return r.status, tries, info

    with ThreadPoolExecutor(min(16, max(1, len(winners)))) as ex:
        paid = list(ex.map(pay_and_settle, winners))
    t_settled = time.monotonic() - t0
    final_orders = [(p[2] or {}).get("order", {}) for p in paid]
    confirmed = sum(o.get("status") in PAID_OK for o in final_orders)
    approved = sum(((p[2] or {}).get("payment") or {}).get("status") == "APPROVED" for p in paid)
    time.sleep(1)
    samples = sampler.stop()
    final = ctx.stock(menu)
    seen = [x for _, x in samples if x is not None] + ([final] if final is not None else [])

    expect_win = min(n, s)
    c = Checks()
    c[f"주문 {n}건 모두 201 접수 또는 409 SOLD_OUT"] = len(created) + len(rejected) == n
    c[f"결제 단계까지 간 주문 정확히 {expect_win}건"] = len(winners) == expect_win
    c[f"나머지 {n - expect_win}건은 SOLD_OUT(409 거절 또는 Saga 취소)"] = len(rejected) + len(saga_sold_out) == n - expect_win
    c[f"결제한 주문 모두 CONFIRMED, 확정 {expect_win}건(초과 판매 0)"] = confirmed == len(winners) == expect_win
    c["결제 기록(APPROVED) 수 = 확정 주문 수"] = approved == confirmed
    c["재고가 한 번도 음수가 아님"] = bool(seen) and min(seen) >= 0
    c[f"최종 재고 {max(s - n, 0)}"] = final == max(s - n, 0)
    c.show("L-1", f"재고 {s}개에 동시 주문 {n}건")
    write_result(ctx, "L-1", "재고 경합(초과 판매 방지)", {"orders": n, "stock": s, "menu": menu, "price": a.price,
                 "mockPgDelayMs": a.mock_pg_delay_ms, "paymentTimeoutSeconds": a.payment_timeout}, started, c,
                 {"accepted": len(created), "rejected409SoldOut": len(rejected), "sagaSoldOut": len(saga_sold_out),
                  "winners": len(winners), "confirmed": confirmed, "paymentsApproved": approved,
                  "otherResponses": dict(others), "initialStock": initial, "finalStock": final,
                  "minStockSeen": min(seen) if seen else None},
                 {"burstSeconds": round(t_burst, 2), "classifiedSeconds": round(t_classified, 2),
                  "allSettledSeconds": round(t_settled, 2)},
                 {"winners": winners, "payCallbacks": [{"status": p[0], "tries": p[1]} for p in paid],
                  "stockSamples": samples})
    return c.passed


# ── L-2 멱등 키 연타 ───────────────────────────────────
def l2(ctx):
    a = ctx.args
    n = a.repeats
    menu = a.menu or "l2-idem"
    confirm(a, 6 + n + a.pay_repeats + 20, f"L-2 같은 멱등 키로 {n}번 연타")
    started = now_iso()
    ctx.set_menu(menu, "멱등 확인 메뉴(L-2)", a.stock, a.price)
    initial = ctx.stock(menu)
    key = str(uuid.uuid4())
    t0 = time.monotonic()
    results = burst(n, lambda _: ctx.create_order(menu, key=key))
    t_burst = time.monotonic() - t0
    codes = Counter(r.status for r in results)
    ids = {r.body.get("orderId") for r in results if r.ok}
    log(f"응답 {dict(codes)}, 주문 ID {len(ids)}개")
    oid = next(iter(ids)) if len(ids) == 1 else None
    pay_codes, info = [], None
    if oid:
        first = ctx.wait_order(oid, not_pending, timeout=60)
        amount = first["order"]["totalAmount"] if first else 0
        # 결제 완료 버튼 연타도 흉내 낸다: 같은 주문에 결제 콜백을 동시에 여러 번
        pay_codes = [r.status for r in burst(a.pay_repeats, lambda _: ctx.pay_when_ready(oid, amount)[0])]
        info = ctx.wait_order(oid, settled, timeout=90)
    final = ctx.stock(menu)
    order = (info or {}).get("order", {})
    payment = (info or {}).get("payment") or {}

    c = Checks()
    c[f"{n}건 모두 2xx"] = sum(v for k, v in codes.items() if 200 <= k < 300) == n
    c["주문 ID 1개로 수렴"] = len(ids) == 1
    c["201(새 주문)은 1건, 나머지는 200(duplicate)"] = codes.get(201, 0) == 1 and codes.get(200, 0) == n - 1
    c["주문 CONFIRMED"] = order.get("status") in PAID_OK
    c["결제 기록 1건(APPROVED)"] = payment.get("status") == "APPROVED"
    c["결제 콜백 중 202가 1건 이상(나머지는 409 이미 처리)"] = 202 in pay_codes and all(x in (202, 409) for x in pay_codes)
    c[f"재고 1개만 차감({initial} → {initial - 1 if initial is not None else '?'})"] = (
        initial is not None and final == initial - 1)
    c.show("L-2", f"같은 멱등 키로 {n}번 연타")
    write_result(ctx, "L-2", "멱등 키 연타", {"repeats": n, "payRepeats": a.pay_repeats, "menu": menu,
                 "stock": a.stock, "mockPgDelayMs": a.mock_pg_delay_ms}, started, c,
                 {"statusCodes": {str(k): v for k, v in codes.items()}, "distinctOrderIds": len(ids),
                  "payCallbackCodes": dict(Counter(map(str, pay_codes))), "initialStock": initial, "finalStock": final,
                  "paymentStatus": payment.get("status")},
                 {"burstSeconds": round(t_burst, 2)}, {"orderId": oid, "orderStatus": outcome(order) if order else None})
    return c.passed


# ── L-3 지속 부하 ──────────────────────────────────────
def l3(ctx):
    a = ctx.args
    total = int(a.rate * a.minutes)
    interval = 60.0 / a.rate
    menus = [(f"l3-{chr(97 + i)}", f"부하 메뉴 {chr(65 + i)}(L-3)", a.price + 500 * i) for i in range(a.menus)]
    lo, hi = a.pay_delay
    confirm(a, len(menus) * 2 + total * 4, f"L-3 분당 {a.rate}건 × {a.minutes}분 = 주문 {total}건, "
                                           f"미결제 비율 {a.unpaid_ratio}")
    started = now_iso()
    for mid, name, price in menus:
        ctx.set_menu(mid, name, a.stock, price)

    lock = threading.Lock()
    records = []           # 주문마다 {orderId, unpaid, created, payStatus, payTries, t}
    lags = []
    stop = threading.Event()
    rng = random.Random(a.seed)

    def task(i, scheduled):
        lag = time.monotonic() - scheduled
        mid = menus[i % len(menus)][0]
        unpaid = rng.random() < a.unpaid_ratio
        r = ctx.create_order(mid)
        rec = {"i": i, "created": r.status, "kind": r.kind, "unpaid": unpaid, "t": round(time.monotonic() - t0, 2)}
        if r.ok:
            rec["orderId"] = r.body["orderId"]
            if not unpaid:
                time.sleep(rng.uniform(lo, hi))  # 결제창에서 머무는 시간
                pr, tries = ctx.pay_when_ready(rec["orderId"], r.body["totalAmount"])
                rec["payStatus"], rec["payTries"] = pr.status, tries
        with lock:
            records.append(rec)
            lags.append(lag)

    def progress():
        while not stop.wait(10):
            st = ctx.stats.summary().get("POST /orders", {})
            with lock:
                done = len(records)
                paid = sum(1 for x in records if x.get("payStatus") == 202)
            log(f"진행: 보냄 {sent[0]}/{total}, 완료 {done}, 결제 {paid}, 429 {ctx.stats.total('throttle429')}, "
                f"WAF403 {ctx.stats.total('waf403')}, 주문 p95 {st.get('latencyMs', {}).get('p95')}ms")

    sent = [0]
    threading.Thread(target=progress, daemon=True).start()
    t0 = time.monotonic()
    with ThreadPoolExecutor(a.workers) as ex:
        for i in range(total):
            target = t0 + i * interval   # 일정한 간격으로 내보낸다(속도 제어, 몰아 보내지 않음)
            delay = target - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            ex.submit(task, i, target)
            sent[0] += 1
    t_send = time.monotonic() - t0
    stop.set()
    log(f"주문 {total}건 전송·결제 완료 {t_send:.1f}초. {a.settle}초 뒤 최종 상태를 읽는다")
    time.sleep(a.settle)

    created = [x for x in records if "orderId" in x]
    final = {}

    def read(x):
        info = ctx.get_order(x["orderId"])
        return x["orderId"], (info or {}).get("order", {})

    pending = created
    for _ in range(4):
        with ThreadPoolExecutor(8) as ex:
            for oid, o in ex.map(read, pending):
                final[oid] = o
        pending = [x for x in created if not x["unpaid"] and final.get(x["orderId"], {}).get("status") not in TERMINAL]
        if not pending:
            break
        time.sleep(5)

    unpaid = [x for x in created if x["unpaid"]]
    if a.wait_unpaid and unpaid:
        timeout = a.payment_timeout or 600
        wait_until = t0 + max(x["t"] for x in unpaid) + timeout + 30
        log(f"미결제 {len(unpaid)}건의 결제 시간 초과({timeout}초)를 기다린다 (약 {max(0, wait_until - time.monotonic()):.0f}초)")
        time.sleep(max(0, wait_until - time.monotonic()))
        with ThreadPoolExecutor(8) as ex:
            for oid, o in ex.map(read, unpaid):
                final[oid] = o

    outcomes = Counter(outcome(o) if o else "UNKNOWN" for o in final.values())
    paid_ok = [x for x in created if x.get("payStatus") == 202]
    paid_confirmed = sum(final.get(x["orderId"], {}).get("status") in PAID_OK for x in paid_ok)
    create_kinds = Counter(x["kind"] for x in records)
    summary = ctx.stats.summary()
    post = summary.get("POST /orders", {})
    errors5xx = sum(v for k, v in post.get("statusCodes", {}).items() if k.startswith("5") or k == "0")

    c = Checks()
    c[f"계획한 주문 {total}건을 모두 보냄"] = len(records) == total
    c["주문 생성 5xx·연결 오류 0"] = errors5xx == 0
    c["WAF 차단(403) 없음(L-3 동안 한도 상향)"] = ctx.stats.total("waf403") == 0
    c["결제 콜백이 받아들여진 주문은 모두 CONFIRMED 이후 상태"] = paid_confirmed == len(paid_ok)
    if a.wait_unpaid and unpaid:
        c["미결제 주문 모두 CANCELLED/PAYMENT_TIMEOUT"] = all(
            final.get(x["orderId"], {}).get("cancelReason") == "PAYMENT_TIMEOUT" for x in unpaid)
    c.show("L-3", f"분당 {a.rate}건 × {a.minutes}분")
    for ep in ("POST /orders", "POST /orders/{id}/payment"):
        lat = summary.get(ep, {}).get("latencyMs", {})
        print(f"        {ep}: p50 {lat.get('p50')}ms, p95 {lat.get('p95')}ms, p99 {lat.get('p99')}ms "
              f"(n={lat.get('n')}), 코드 {summary.get(ep, {}).get('statusCodes')}")
    print(f"        주문 결과: {dict(outcomes)}")
    write_result(ctx, "L-3", "지속 부하", {"ratePerMin": a.rate, "minutes": a.minutes, "orders": total,
                 "unpaidRatio": a.unpaid_ratio, "payDelaySec": [lo, hi], "menus": [m[0] for m in menus],
                 "stockPerMenu": a.stock, "workers": a.workers, "mockPgDelayMs": a.mock_pg_delay_ms,
                 "paymentTimeoutSeconds": a.payment_timeout, "waitUnpaid": a.wait_unpaid}, started, c,
                 {"sent": len(records), "accepted": len(created), "createKinds": dict(create_kinds),
                  "throttled429": ctx.stats.total("throttle429"), "waf403": ctx.stats.total("waf403"),
                  "paidAccepted": len(paid_ok), "paidConfirmed": paid_confirmed, "leftUnpaid": len(unpaid),
                  "outcomes": dict(outcomes),
                  "createErrorRate": round(1 - post.get("statusCodes", {}).get("201", 0) / max(1, total), 4)},
                 {"sendSeconds": round(t_send, 1), "achievedPerMin": round(len(records) / max(t_send, 1e-9) * 60, 1),
                  "schedulerLagMs": percentiles(sorted(x * 1000 for x in lags))},
                 {"perOrder": sorted(records, key=lambda x: x["i"])[:2000]})
    return c.passed


# ── L-4 결제 시간 초과 후 재고 복구 ────────────────────
def l4(ctx):
    a = ctx.args
    timeout = a.payment_timeout or 600
    n_unpaid, n_paid, s = a.unpaid, a.paid, a.stock
    if s < n_unpaid + n_paid:
        sys.exit("--stock은 --unpaid + --paid 이상이어야 한다")
    menu = a.menu or "l4-timeout"
    polls = int((timeout + 40) / a.poll) + 1  # 보통 시간 초과 뒤 수십 초 안에 끝난다(최대 timeout+120초까지 봄)
    confirm(a, 5 + (n_unpaid + n_paid) * 4 + polls * (n_unpaid + 1), f"L-4 미결제 {n_unpaid}건, 결제 {n_paid}건, "
                                                                     f"결제 대기 {timeout}초")
    started = now_iso()
    ctx.set_menu(menu, "시간 초과 확인 메뉴(L-4)", s, a.price)
    initial = ctx.stock(menu)
    t0 = time.monotonic()
    made = []
    for i in range(n_unpaid + n_paid):
        r = ctx.create_order(menu, timeout_s=timeout)
        if r.ok:
            made.append({"orderId": r.body["orderId"], "amount": r.body["totalAmount"], "unpaid": i < n_unpaid})
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda x: ctx.wait_order(x["orderId"], not_pending, timeout=60), made))
    reserved = ctx.stock(menu)
    log(f"주문 {len(made)}건 결제 대기, 재고 {initial} → {reserved}. 결제 {n_paid}건만 결제한다")
    paid = [x for x in made if not x["unpaid"]]
    unpaid = [x for x in made if x["unpaid"]]
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda x: ctx.pay_when_ready(x["orderId"], x["amount"]), paid))
        paid_infos = list(ex.map(lambda x: ctx.wait_order(x["orderId"], settled, timeout=90), paid))
    after_paid = ctx.stock(menu)

    log(f"미결제 {len(unpaid)}건이 {timeout}초 뒤 취소되고 재고가 돌아오는지 {a.poll}초마다 본다")
    samples, done = [], {}
    end = t0 + timeout + 120
    while time.monotonic() < end:
        st = ctx.stock(menu)
        samples.append([round(time.monotonic() - t0, 1), st])
        for x in unpaid:
            if x["orderId"] not in done:
                info = ctx.get_order(x["orderId"])
                o = (info or {}).get("order", {})
                if o.get("status") in TERMINAL:
                    done[x["orderId"]] = {"outcome": outcome(o), "observedAtSec": round(time.monotonic() - t0, 1)}
        if len(done) == len(unpaid) and st == s - len(paid):
            break
        time.sleep(a.poll)
    final = ctx.stock(menu)
    late = ctx.pay(unpaid[0]["orderId"], unpaid[0]["amount"]).status if unpaid else None
    restored_at = next((t for t, x in samples if x == s - len(paid)), None)

    c = Checks()
    c[f"주문 {n_unpaid + n_paid}건 모두 접수"] = len(made) == n_unpaid + n_paid
    c[f"결제 대기 중 재고 예약됨({s} → {s - len(made)})"] = reserved == s - len(made)
    c[f"결제한 {len(paid)}건은 CONFIRMED"] = all((i or {}).get("order", {}).get("status") in PAID_OK for i in paid_infos)
    c[f"미결제 {len(unpaid)}건 모두 CANCELLED/PAYMENT_TIMEOUT"] = (
        len(done) == len(unpaid) and all(d["outcome"] == "CANCELLED/PAYMENT_TIMEOUT" for d in done.values()))
    c[f"재고 자동 복구({s - len(made)} → {s - len(paid)})"] = final == s - len(paid)
    c["시간 초과 뒤 늦은 결제 콜백은 409"] = late == 409 if unpaid else True
    c.show("L-4", f"미결제 {len(unpaid)}건 결제 시간 초과({timeout}초) 후 재고 복구")
    write_result(ctx, "L-4", "결제 시간 초과 후 재고 복구", {"unpaid": n_unpaid, "paid": n_paid, "stock": s, "menu": menu,
                 "paymentTimeoutSeconds": timeout, "pollSeconds": a.poll, "mockPgDelayMs": a.mock_pg_delay_ms},
                 started, c,
                 {"initialStock": initial, "reservedStock": reserved, "afterPaidStock": after_paid, "finalStock": final,
                  "lateCallbackStatus": late, "outcomes": dict(Counter(d["outcome"] for d in done.values()))},
                 {"stockRestoredAtSec": restored_at, "cancelObservedAtSec": sorted(d["observedAtSec"] for d in done.values())},
                 {"orders": [{"orderId": x["orderId"], "unpaid": x["unpaid"], **done.get(x["orderId"], {})} for x in made],
                  "stockSamples": samples})
    return c.passed


# ── L-5 WAF 속도 기반 차단 ─────────────────────────────
def l5(ctx):
    a = ctx.args
    rate = min(a.rate, a.max_rps)
    expect_block = a.count > a.waf_limit
    plan = (f"L-5 {a.path}에 {a.count}건, 초당 {rate}건(약 {a.count / rate:.0f}초), WAF 한도 IP당 5분 {a.waf_limit}건 → "
            + ("한도를 넘으므로 차단을 기대" if expect_block else "한도 미만이라 차단되지 않아야 함"))
    if a.dry_run:
        log("[dry-run] 요청은 보내지 않는다")
        log(plan)
        log(f"차단 기대 시점: 누적 {a.waf_limit}건 이후, WAF 집계 지연(보통 수십 초)만큼 늦게. "
            f"{a.stop_after_blocked}건 차단되면 멈춘다. 차단은 5분 창의 요청 수가 한도 밑으로 내려가면 풀린다")
        return True
    confirm(a, a.count + (20 if a.probe_recovery else 0), plan)
    started = now_iso()
    rows, lock = [], threading.Lock()
    halt = threading.Event()
    first = {}
    t0 = time.monotonic()

    def one(i):
        if halt.is_set():
            return
        r = ctx.http("GET", a.path, endpoint="GET " + a.path.split("?")[0])
        t = round(time.monotonic() - t0, 2)
        with lock:
            rows.append([i, t, r.status, r.kind])
            if r.kind == "waf403" and not first:
                first.update({"index": i, "atSec": t, "sentSoFar": len(rows), "at": now_iso(),
                              "bodySnippet": r.snippet[:120]})
                log(f"WAF 차단 시작: {i + 1}번째 요청, 시작 {t}초 뒤, 그때까지 응답 {len(rows)}건")
            if sum(1 for x in rows if x[3] == "waf403") >= a.stop_after_blocked:
                halt.set()
            if len(rows) % 100 == 0:
                log(f"진행: {len(rows)}건, 코드 {dict(Counter(x[2] for x in rows))}")

    interval = 1.0 / rate
    with ThreadPoolExecutor(16) as ex:
        for i in range(a.count):
            if halt.is_set():
                break
            delay = t0 + i * interval - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            ex.submit(one, i)
    t_send = time.monotonic() - t0
    recovered = None
    if a.probe_recovery and first:
        log("차단이 풀리는지 30초마다 1건씩 확인한다(최대 10분)")
        end = time.monotonic() + 600
        while time.monotonic() < end:
            time.sleep(30)
            r = ctx.http("GET", a.path, endpoint="probe " + a.path.split("?")[0])
            if r.kind != "waf403":
                recovered = round(time.monotonic() - t0, 1)
                log(f"차단 해제 확인: 시작 {recovered}초 뒤 ({r.status})")
                break

    rows.sort()
    kinds = Counter(x[3] for x in rows)
    before = [x for x in rows if not first or x[0] < first["index"]]
    c = Checks()
    if expect_block:
        c["WAF 403 차단 발생"] = bool(first)
        c["차단 응답은 앱 오류 형식({code})이 아님(WAF가 막음)"] = kinds.get("app403", 0) == 0 and bool(first)
    else:
        c["한도 미만이라 WAF 차단 없음"] = not first
    c["차단 전 요청은 모두 2xx"] = all(x[3] == "2xx" for x in before)
    c.show("L-5", f"한 IP에서 {len(rows)}건")
    write_result(ctx, "L-5", "WAF 속도 기반 차단", {"count": a.count, "rps": rate, "path": a.path,
                 "wafLimitPer5Min": a.waf_limit, "stopAfterBlocked": a.stop_after_blocked,
                 "probeRecovery": a.probe_recovery}, started, c,
                 {"sent": len(rows), "kinds": dict(kinds), "statusCodes": dict(Counter(str(x[2]) for x in rows))},
                 {"sendSeconds": round(t_send, 1), "firstBlock": first or None, "recoveredAtSec": recovered},
                 {"timeline": rows[-300:] if len(rows) > 300 else rows})
    return c.passed


# ── 인자 ───────────────────────────────────────────────
def parse():
    p = argparse.ArgumentParser(description="부하 시연 L-1 ~ L-5", formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    p.add_argument("cdn_url", help="CloudFront 주소(예: https://xxxx.cloudfront.net)")
    p.add_argument("--truck", default="truck-demo", help="주문을 보낼 트럭")
    p.add_argument("--accounts", default=str(DEFAULT_ACCOUNTS), help="시연 계정 파일(역할 이메일 비밀번호)")
    p.add_argument("--max-rps", type=float, default=20, help="모든 API 요청의 초당 상한(토큰 버킷)")
    p.add_argument("--burst", type=int, default=50, help="토큰 버킷 크기(동시 몰림 허용량, L-1 동시 주문 수 이상)")
    p.add_argument("--yes", action="store_true", help="요청 100건 초과 확인을 건너뛴다")
    p.add_argument("--mock-pg-delay-ms", type=int, default=1500, help="testFlags.mockPgDelayMs(모의 승인 지연, 0이면 안 보냄)")
    p.add_argument("--payment-timeout", type=int, default=60,
                   help="testFlags.paymentTimeoutSeconds(10~900, 0이면 서버 기본 600초)")
    p.add_argument("--price", type=int, default=5000)
    p.add_argument("--timeout", type=float, default=30, help="요청 하나의 제한 시간(초)")
    p.add_argument("--out", default=None, help="결과 JSON 폴더(기본 docs/verification/load)")
    sub = p.add_subparsers(dest="scenario", required=True, metavar="L-1|L-2|L-3|L-4|L-5")

    s1 = sub.add_parser("L-1", help="재고 N개에 동시 주문 M건")
    s1.add_argument("--orders", type=int, default=50)
    s1.add_argument("--stock", type=int, default=10)
    s1.add_argument("--menu", default=None, help="메뉴 ID(기본 l1-limited)")
    s1.add_argument("--sample-interval", type=float, default=1.0, help="재고 표본 간격(초)")

    s2 = sub.add_parser("L-2", help="같은 멱등 키로 연타")
    s2.add_argument("--repeats", type=int, default=20)
    s2.add_argument("--pay-repeats", type=int, default=3, help="결제 콜백 동시 연타 수")
    s2.add_argument("--stock", type=int, default=100)
    s2.add_argument("--menu", default=None, help="메뉴 ID(기본 l2-idem)")

    s3 = sub.add_parser("L-3", help="분당 N건 주문을 M분간")
    s3.add_argument("--rate", type=float, default=30, help="분당 주문 수")
    s3.add_argument("--minutes", type=float, default=2)
    s3.add_argument("--unpaid-ratio", type=float, default=0.1, help="결제하지 않고 둘 비율(L-4로 이어짐)")
    s3.add_argument("--pay-delay", type=float, nargs=2, default=[1.0, 4.0], metavar=("MIN", "MAX"),
                    help="주문 뒤 결제 콜백까지 무작위 지연(초)")
    s3.add_argument("--menus", type=int, default=3, help="번갈아 주문할 메뉴 수(l3-a, l3-b, ...)")
    s3.add_argument("--stock", type=int, default=100000, help="메뉴별 재고(품절 없이 처리량만 보려고 크게)")
    s3.add_argument("--workers", type=int, default=64, help="동시 작업 스레드 수")
    s3.add_argument("--settle", type=float, default=15, help="전송이 끝난 뒤 최종 상태를 읽기 전 대기(초)")
    s3.add_argument("--wait-unpaid", action="store_true", help="미결제 주문의 시간 초과까지 기다려 PAYMENT_TIMEOUT 확인")
    s3.add_argument("--seed", type=int, default=None)

    s4 = sub.add_parser("L-4", help="미결제 주문의 시간 초과 후 재고 복구")
    s4.add_argument("--unpaid", type=int, default=3)
    s4.add_argument("--paid", type=int, default=1)
    s4.add_argument("--stock", type=int, default=5)
    s4.add_argument("--poll", type=float, default=5, help="재고·상태 확인 간격(초)")
    s4.add_argument("--menu", default=None, help="메뉴 ID(기본 l4-timeout)")

    s5 = sub.add_parser("L-5", help="한 IP에서 WAF 한도 초과")
    s5.add_argument("--count", type=int, default=1500, help="보낼 요청 수(WAF 한도보다 많게)")
    s5.add_argument("--rate", type=float, default=20, help="초당 요청 수(--max-rps를 넘지 못함)")
    s5.add_argument("--waf-limit", type=int, default=1000, help="배포된 WAF 한도(IP당 5분, 계산과 판정용)")
    s5.add_argument("--path", default="/trucks?v=l5", help="/api 아래 경로. 기본은 캐시되는 공개 조회라 백엔드 부담이 없다")
    s5.add_argument("--stop-after-blocked", type=int, default=30, help="WAF 403이 이만큼 나오면 멈춘다")
    s5.add_argument("--probe-recovery", action="store_true", help="차단 뒤 30초마다 1건씩 보내 풀리는 시점 기록")
    s5.add_argument("--dry-run", action="store_true", help="요청 없이 계획만 출력")
    args = p.parse_args()
    if not 0 < args.max_rps <= 200:
        p.error("--max-rps는 0 초과 200 이하")
    if args.payment_timeout and not 10 <= args.payment_timeout <= 900:
        p.error("--payment-timeout은 10~900(또는 0)")
    return args


SCENARIOS = {"L-1": l1, "L-2": l2, "L-3": l3, "L-4": l4, "L-5": l5}

if __name__ == "__main__":
    ARGS = parse()
    CTX = Ctx(ARGS)
    log(f"API {CTX.api}, 트럭 {CTX.truck}, 시나리오 {ARGS.scenario}")
    ok = SCENARIOS[ARGS.scenario](CTX)
    sys.exit(0 if ok else 1)
