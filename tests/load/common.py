"""부하 시연(L-1 ~ L-5) 공용 도구. 표준 라이브러리만 쓴다.

- 모든 API 요청은 CloudFront(/api)로 보내고, 전역 토큰 버킷(--max-rps, --burst)을 거친다.
- 로그인은 tests/run_scenarios.py와 같다: config.json의 Cognito 설정 + USER_PASSWORD_AUTH,
  계정은 ~/.config/foodtruck/demo-accounts.txt(역할 이메일 비밀번호). 토큰·비밀번호는 화면과 결과 JSON에 남기지 않는다.
- 응답마다 지연(ms)과 상태 코드를 모은다. 403은 본문 형식으로 WAF 차단과 앱·API Gateway 거절을 나눈다.
"""
import datetime
import json
import math
import random
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DEFAULT_OUT = REPO / "docs" / "verification" / "load"
DEFAULT_ACCOUNTS = Path.home() / ".config" / "foodtruck" / "demo-accounts.txt"
KST = datetime.timezone(datetime.timedelta(hours=9))
TERMINAL = {"CONFIRMED", "CANCELLED", "COOKING", "READY", "COMPLETED"}
PAID_OK = {"CONFIRMED", "COOKING", "READY", "COMPLETED"}


def now_iso():
    return datetime.datetime.now(KST).isoformat(timespec="seconds")


def log(msg):
    print(f"[{datetime.datetime.now(KST).strftime('%H:%M:%S')}] {msg}", flush=True)


# ── 속도 제한 ───────────────────────────────────────────
class TokenBucket:
    """초당 rate개, 최대 capacity개까지 몰아 쓸 수 있는 토큰 버킷. 여러 스레드가 같이 쓴다."""

    def __init__(self, rate, capacity):
        self.rate, self.capacity = float(rate), float(capacity)
        self.tokens, self.last = float(capacity), time.monotonic()
        self.lock = threading.Lock()

    def acquire(self, n=1):
        while True:
            with self.lock:
                now = time.monotonic()
                self.tokens = min(self.capacity, self.tokens + (now - self.last) * self.rate)
                self.last = now
                if self.tokens >= n:
                    self.tokens -= n
                    return
                wait = (n - self.tokens) / self.rate
            time.sleep(wait)


# ── 응답 기록 ───────────────────────────────────────────
class Resp:
    __slots__ = ("status", "body", "kind", "ms", "snippet")

    def __init__(self, status, body, kind, ms, snippet=""):
        self.status, self.body, self.kind, self.ms, self.snippet = status, body, kind, ms, snippet

    @property
    def ok(self):
        return 200 <= self.status < 300

    @property
    def code(self):
        return (self.body or {}).get("code") if isinstance(self.body, dict) else None


def classify(status, body, headers):
    """403을 세 갈래로 나눈다.
    - app403: 앱 Lambda 오류 형식 {"code": ...}
    - apigw403: API Gateway 자체 거절 {"message": "Forbidden"} (API 키 없음 등)
    - waf403: 그 밖(JSON이 아님). CloudFront가 WAF 차단 시 돌려주는 기본 HTML 페이지, x-cache: Error from cloudfront
    """
    if status == 0:
        return "network"
    if status == 429:
        return "throttle429"
    if status != 403:
        return f"{status // 100}xx"
    if isinstance(body, dict) and "code" in body:
        return "app403"
    if isinstance(body, dict) and "message" in body:
        return "apigw403"
    return "waf403"


class Stats:
    def __init__(self):
        self.lock = threading.Lock()
        self.lat = defaultdict(list)           # 엔드포인트 → [ms] (응답을 받은 요청만)
        self.codes = defaultdict(Counter)      # 엔드포인트 → 상태 코드
        self.kinds = defaultdict(Counter)      # 엔드포인트 → 분류(2xx, throttle429, waf403 ...)
        self.first_waf = None

    def record(self, endpoint, r):
        with self.lock:
            if r.status:
                self.lat[endpoint].append(r.ms)
            self.codes[endpoint][str(r.status)] += 1
            self.kinds[endpoint][r.kind] += 1
            if r.kind == "waf403" and self.first_waf is None:
                self.first_waf = now_iso()

    def total(self, kind=None):
        with self.lock:
            return sum(c[kind] if kind else sum(c.values()) for c in self.kinds.values())

    def summary(self):
        with self.lock:
            out = {}
            for ep in sorted(self.codes):
                xs = sorted(self.lat[ep])
                out[ep] = {"count": sum(self.codes[ep].values()), "statusCodes": dict(self.codes[ep]),
                           "kinds": dict(self.kinds[ep]), "latencyMs": percentiles(xs)}
            return out


def percentiles(xs):
    if not xs:
        return {}

    def p(q):  # nearest-rank: 오름차순 ceil(q% × n)번째 값
        return round(xs[min(len(xs), max(1, math.ceil(q / 100 * len(xs)))) - 1], 1)

    return {"n": len(xs), "min": round(xs[0], 1), "p50": p(50), "p95": p(95), "p99": p(99), "max": round(xs[-1], 1),
            "mean": round(sum(xs) / len(xs), 1)}


# ── 실행 문맥 ───────────────────────────────────────────
class Ctx:
    """CloudFront 주소, 로그인 토큰, 속도 제한, 통계를 한곳에 둔다."""

    TOKEN_TTL = 50 * 60  # ID 토큰은 1시간이라 50분마다 다시 로그인한다

    def __init__(self, args):
        self.args = args
        self.cdn = args.cdn_url.rstrip("/")
        self.api = self.cdn + "/api"
        self.truck = args.truck
        self.limiter = TokenBucket(args.max_rps, args.burst)
        self.stats = Stats()
        self._config = None
        self._accounts = None
        self._tokens = {}
        self._tlock = threading.Lock()

    # 설정과 로그인은 필요할 때만 한다(L-5와 --dry-run은 로그인하지 않는다)
    @property
    def config(self):
        if self._config is None:
            with urllib.request.urlopen(f"{self.cdn}/config.json", timeout=15) as r:
                self._config = json.loads(r.read())
        return self._config

    def token(self, role):
        with self._tlock:
            got = self._tokens.get(role)
            if got and time.time() - got[1] < self.TOKEN_TTL:
                return got[0]
            if self._accounts is None:
                self._accounts = load_accounts(self.args.accounts)
            if role not in self._accounts:
                sys.exit(f"계정 파일에 '{role}' 역할이 없다: {self.args.accounts}")
            tok = cognito_login(self.config, *self._accounts[role])
            self._tokens[role] = (tok, time.time())
            return tok

    # ── HTTP ──
    def http(self, method, path, body=None, headers=None, role=None, endpoint=None, limit=True, base=None):
        if limit:
            self.limiter.acquire()
        h = {"Content-Type": "application/json", **(headers or {})}
        if role:
            h["Authorization"] = self.token(role)
        url = (base or self.api) + path
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, method=method, data=data, headers=h)
        t0 = time.perf_counter()
        resp_headers = {}
        try:
            with urllib.request.urlopen(req, timeout=self.args.timeout) as r:
                raw, status, resp_headers = r.read(), r.status, dict(r.headers)
        except urllib.error.HTTPError as e:
            raw, status, resp_headers = e.read(), e.code, dict(e.headers or {})
        except Exception as e:  # 연결 실패·시간 초과
            r = Resp(0, None, "network", (time.perf_counter() - t0) * 1000, repr(e)[:120])
            if endpoint:
                self.stats.record(endpoint, r)
            return r
        ms = (time.perf_counter() - t0) * 1000
        try:
            parsed = json.loads(raw or b"{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            parsed = None
        r = Resp(status, parsed, classify(status, parsed, resp_headers), ms,
                 "" if parsed is not None else raw[:120].decode(errors="replace"))
        if endpoint:
            self.stats.record(endpoint, r)
        return r

    # ── 도메인 도우미 ──
    def set_menu(self, menu_id, name, stock, price):
        r = self.http("PUT", f"/trucks/{self.truck}/menus/{menu_id}", {"name": name, "price": price, "stock": stock},
                      role="admin", endpoint="PUT /trucks/{t}/menus/{m}")
        if r.status != 200:
            sys.exit(f"메뉴 준비 실패({menu_id}): {r.status} {r.body or r.snippet}")

    def stock(self, menu_id):
        # 캐시 키 v를 매번 바꿔 원본 재고를 읽는다(공개 메뉴 조회는 CloudFront가 5초 캐시)
        r = self.http("GET", f"/trucks/{self.truck}/menus/{menu_id}?v={uuid.uuid4().hex}",
                      endpoint="GET /trucks/{t}/menus/{m}")
        return int(r.body["stock"]) if r.ok and isinstance(r.body, dict) and "stock" in r.body else None

    def test_flags(self, timeout_s=None):
        flags = {"mockPg": True}
        if self.args.mock_pg_delay_ms:
            flags["mockPgDelayMs"] = self.args.mock_pg_delay_ms
        t = self.args.payment_timeout if timeout_s is None else timeout_s
        if t:
            flags["paymentTimeoutSeconds"] = t
        return flags

    def create_order(self, menu_id, qty=1, key=None, timeout_s=None):
        body = {"truckId": self.truck, "items": [{"menuId": menu_id, "qty": qty}],
                "testFlags": self.test_flags(timeout_s)}
        return self.http("POST", "/orders", body, {"Idempotency-Key": key or str(uuid.uuid4())}, role="tester",
                         endpoint="POST /orders")

    def get_order(self, order_id):
        r = self.http("GET", f"/orders/{order_id}", role="tester", endpoint="GET /orders/{id}")
        return r.body if r.ok else None

    def pay(self, order_id, amount):
        return self.http("POST", f"/orders/{order_id}/payment",
                         {"result": "success", "amount": amount, "paymentKey": f"mock-{uuid.uuid4().hex[:12]}"},
                         role="tester", endpoint="POST /orders/{id}/payment")

    def pay_when_ready(self, order_id, amount, tries=15, interval=1.0):
        """결제 콜백을 보낸다. 아직 PENDING(재고 예약 중)이라 409가 오면 잠시 뒤 다시 보낸다.
        돌려주는 값: (마지막 응답, 시도 횟수)"""
        r = None
        for i in range(1, tries + 1):
            r = self.pay(order_id, amount)
            if r.status == 409 and (r.body or {}).get("status") == "PENDING":
                time.sleep(interval)
                continue
            if r.kind in ("throttle429", "network") or r.status >= 500:
                time.sleep(interval + random.random())
                continue
            return r, i
        return r, tries

    def wait_order(self, order_id, pred, timeout=60, interval=1.5):
        end = time.time() + timeout
        info = None
        while time.time() < end:
            info = self.get_order(order_id)
            if info and pred(info["order"]):
                return info
            time.sleep(interval)
        return info


def load_accounts(path):
    accounts = {}
    for line in Path(path).read_text().splitlines():
        parts = line.split()
        if len(parts) == 3 and not line.startswith("#"):
            accounts[parts[0]] = (parts[1], parts[2])
    return accounts


def cognito_login(config, email, password):
    url = f"https://cognito-idp.{config['region']}.amazonaws.com/"
    req = urllib.request.Request(url, method="POST", data=json.dumps({
        "AuthFlow": "USER_PASSWORD_AUTH", "ClientId": config["userPoolClientId"],
        "AuthParameters": {"USERNAME": email, "PASSWORD": password},
    }).encode(), headers={"Content-Type": "application/x-amz-json-1.1",
                          "X-Amz-Target": "AWSCognitoIdentityProviderService.InitiateAuth"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read())["AuthenticationResult"]["IdToken"]


# ── 안전장치와 결과 ─────────────────────────────────────
def confirm(args, estimate, what):
    """예상 요청 수가 100을 넘으면 확인을 받는다(--yes로 생략)."""
    log(f"{what}: 예상 요청 약 {estimate}건, 상한 초당 {args.max_rps}건(버스트 {args.burst})")
    if estimate <= 100 or args.yes:
        return
    if not sys.stdin.isatty():
        sys.exit("요청이 100건을 넘는다. 확인할 수 없는 환경이라 중단한다(실행하려면 --yes)")
    if input("계속할까요? [y/N] ").strip().lower() not in ("y", "yes"):
        sys.exit("중단했다")


class Checks:
    def __init__(self):
        self.items = {}

    def __setitem__(self, name, ok):
        self.items[name] = bool(ok)

    @property
    def passed(self):
        return all(self.items.values())

    def show(self, sid, title):
        print(f"\n[{'PASS' if self.passed else 'FAIL'}] {sid} {title}")
        for name, ok in self.items.items():
            print(f"        {'o' if ok else 'x'} {name}")


def write_result(ctx, scenario, title, params, started, checks, counts, timings, detail):
    out_dir = Path(ctx.args.out) if ctx.args.out else DEFAULT_OUT
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now(KST).strftime("%Y%m%d-%H%M%S")
    path = out_dir / f"{scenario}-{stamp}.json"
    doc = {
        "scenario": scenario, "title": title, "pass": checks.passed if checks else None,
        "startedAt": started, "endedAt": now_iso(),
        "target": {"cdn": ctx.cdn, "truck": ctx.truck},
        "params": params,
        "safety": {"maxRps": ctx.args.max_rps, "burst": ctx.args.burst},
        "checks": checks.items if checks else {},
        "counts": counts, "timings": timings,
        "http": ctx.stats.summary(),
        "detail": detail,
    }
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2))
    log(f"결과 저장: {path}")
    return path
