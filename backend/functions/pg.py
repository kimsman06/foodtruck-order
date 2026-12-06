"""PG 연동부. 모의 PG(검증용)와 토스페이먼츠 실제 API(테스트 키)를 같은 함수로 감싼다.

Step Functions는 예외 클래스 이름으로 재시도·보상을 고르므로 오류는 셋으로만 나눈다.
- PaymentDeclined: 승인 거절(카드 거절, 금액 오류, 키 미설정 등). 재시도해도 결과가 같으니 바로 보상한다.
- RefundFailed: 취소 거절. Saga가 몇 번 재시도한 뒤 수동 환불 대기열로 보낸다.
- PgUnavailable: 5xx·시간 초과·네트워크 오류. 일시 장애라 재시도할 가치가 있다.

보안: 시크릿 키, Authorization 헤더, 카드 정보는 절대 로그에 남기지 않는다. 로그에는 code/message/orderId만 쓴다.

모의 승인 지연(부하 시연): 주문 testFlags.mockPgDelayMs(0~5000)만큼 기다린 뒤 승인·거절한다. 실제 PG 응답 시간을
흉내 내 Lambda 동시 실행과 Saga 진행이 실제와 비슷하게 보이게 하려는 것이다. 값이 없으면 기다리지 않는다(T-1~T-15 그대로).
호출하는 process_payment는 이 값을 넘기지 않으므로, 모의 PG일 때만 주문 테이블에서 testFlags를 읽는다
(결제 함수는 이미 주문 테이블 읽기 권한이 있다).
"""
import base64
import datetime
import http.client
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

import boto3

API_BASE = "https://api.tosspayments.com/v1/payments"
TIMEOUT_SECONDS = 10  # Lambda 제한 시간(30초) 안에 승인 + 상태 조회 두 번까지 들어가도록
SECRET_CACHE_SECONDS = 300  # 키를 바꿨을 때 실행 중인 컨테이너도 이 시간 안에 새 키를 읽게 한다
KEY_PREFIXES = ("test_sk_", "test_gsk_", "live_sk_", "live_gsk_")
# 모의 승인 지연 상한. 결제 Lambda 제한 시간 30초 안에서 주문 조회와 Saga 재시도(PgUnavailable)까지 넉넉히 들어간다
MOCK_DELAY_MAX_MS = 5000

# 4xx지만 토스 쪽 일시 장애라 다시 보내면 성공할 수 있는 코드
RETRYABLE_CODES = {
    "PROVIDER_ERROR",
    "IDEMPOTENT_REQUEST_PROCESSING",  # 같은 멱등 키 요청이 아직 처리 중
    "FAILED_INTERNAL_SYSTEM_PROCESSING",
    "FAILED_PAYMENT_INTERNAL_SYSTEM_PROCESSING",
}


class PaymentDeclined(Exception):
    pass


class RefundFailed(Exception):
    pass


class PgUnavailable(Exception):
    pass


class _TossError(Exception):
    """토스가 돌려준 업무 오류(4xx). 호출하는 쪽이 PaymentDeclined/RefundFailed로 바꾼다."""

    def __init__(self, status, code, message):
        super().__init__(f"{code}: {message}")
        self.status, self.code, self.message = status, code, message


# ── 시크릿 키 (컨테이너당 한 번 읽고 잠시 캐시) ─────────────────────

_secret_cache = {"value": None, "at": 0.0}
_sm_client = None


def _log(**fields):
    print(json.dumps({"component": "pg", **fields}, ensure_ascii=False))


def _secret_key():
    """설정된 시크릿 키를 돌려준다. 자리표시자(배포 때 만든 무작위 값)면 None."""
    global _sm_client
    cached = _secret_cache["value"]
    if cached and time.time() - _secret_cache["at"] < SECRET_CACHE_SECONDS:
        return cached
    secret_id = os.environ.get("TOSS_SECRET_ID")
    if not secret_id:
        return None
    if _sm_client is None:
        _sm_client = boto3.client("secretsmanager")
    value = (_sm_client.get_secret_value(SecretId=secret_id).get("SecretString") or "").strip()
    if not value.startswith(KEY_PREFIXES):
        # 자리표시자는 캐시하지 않는다. 키를 넣은 직후 다음 호출에서 바로 읽히게 하려고
        return None
    _secret_cache.update(value=value, at=time.time())
    return value


# ── HTTP ─────────────────────────────────────────────────────────

def _request(op, method, path, body, *, order_id, idempotency_key=None, not_configured=PaymentDeclined):
    key = _secret_key()
    if not key:
        _log(op=op, orderId=order_id, code="SECRET_NOT_CONFIGURED")
        raise not_configured("토스 시크릿 키가 설정되지 않았다. scripts/set-toss-secret.sh로 테스트 키를 넣어야 한다")

    headers = {
        "Authorization": "Basic " + base64.b64encode(f"{key}:".encode()).decode(),
        "Content-Type": "application/json",
        "User-Agent": "foodtruck-order/1.0",
    }
    if idempotency_key:
        # Step Functions가 같은 단계를 다시 실행해도 토스가 같은 요청으로 보고 한 번만 처리한다
        headers["Idempotency-Key"] = idempotency_key[:300]
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API_BASE + path, data=data, headers=headers, method=method)

    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as err:
        status = err.code
        try:
            payload = json.loads(err.read() or b"{}")
        except ValueError:
            payload = {}
        code = payload.get("code") or f"HTTP_{status}"
        message = payload.get("message") or ""
        _log(op=op, orderId=order_id, httpStatus=status, code=code, message=message)
        if status >= 500 or status == 429 or code in RETRYABLE_CODES:
            raise PgUnavailable(f"토스 일시 장애 {status} {code}") from None
        raise _TossError(status, code, message) from None
    except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException) as err:
        # URLError의 reason에는 키가 들어가지 않는다. 예외 종류만 남긴다
        _log(op=op, orderId=order_id, code="NETWORK_ERROR", message=type(err).__name__)
        raise PgUnavailable(f"토스 연결 실패: {type(err).__name__}") from None


def _payment_path(payment_key, suffix=""):
    return "/" + urllib.parse.quote(payment_key, safe="") + suffix


def _to_ms(iso):
    try:
        return int(datetime.datetime.fromisoformat(iso).timestamp() * 1000)
    except (TypeError, ValueError):
        return int(time.time() * 1000)


def _approval(payment, amount):
    """토스 Payment 객체에서 저장해도 되는 필드만 골라낸다(카드 번호 등은 버린다)."""
    return {
        "paymentKey": payment.get("paymentKey"),
        "approvedAmount": amount,
        "approvedAt": _to_ms(payment.get("approvedAt")),
        "method": payment.get("method"),
        "status": payment.get("status"),
    }


# ── 모의 승인 지연 ─────────────────────────────────────────────────

_orders_table = None


def _clamp_delay(raw):
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 0
    return min(max(value, 0), MOCK_DELAY_MAX_MS)


def _order_delay_ms(order_id):
    """주문의 testFlags.mockPgDelayMs. 읽지 못하면 0(지연은 시연용이라 결제를 실패시키지 않는다)."""
    global _orders_table
    table_name = os.environ.get("ORDERS_TABLE")
    if not table_name:
        return 0
    try:
        if _orders_table is None:
            _orders_table = boto3.resource("dynamodb").Table(table_name)
        item = _orders_table.get_item(Key={"pk": f"ORDER#{order_id}"}, ProjectionExpression="testFlags").get("Item")
    except Exception as err:  # noqa: BLE001
        _log(op="mockDelay", orderId=order_id, code="LOOKUP_FAILED", message=type(err).__name__)
        return 0
    return ((item or {}).get("testFlags") or {}).get("mockPgDelayMs")


def _mock_wait(order_id, delay_ms):
    wait = _clamp_delay(_order_delay_ms(order_id) if delay_ms is None else delay_ms)
    if wait:
        time.sleep(wait / 1000)


# ── 공개 함수 ─────────────────────────────────────────────────────

def approve(order_id, payment_key, amount, *, mock, simulate=None, delay_ms=None):
    """결제 승인. 금액 검증은 호출하는 쪽에서 끝낸 뒤 서버가 계산한 금액으로 부른다.

    delay_ms: 모의 승인 지연(ms). None이면 주문의 testFlags.mockPgDelayMs를 읽는다. 실제 토스 호출에는 쓰지 않는다.
    """
    if mock:
        _mock_wait(order_id, delay_ms)
        if simulate == "fail":
            raise PaymentDeclined(f"PG 승인 거절: {order_id}")
        return {"paymentKey": payment_key, "approvedAmount": amount, "approvedAt": int(time.time() * 1000),
                "method": "MOCK", "status": "DONE"}

    if not payment_key:
        raise PaymentDeclined(f"paymentKey 없음: {order_id}")
    try:
        payment = _request("confirm", "POST", "/confirm",
                           {"paymentKey": payment_key, "orderId": order_id, "amount": amount},
                           order_id=order_id, idempotency_key=f"confirm-{order_id}")
    except _TossError as err:
        if err.code != "ALREADY_PROCESSED_PAYMENT":
            raise PaymentDeclined(f"PG 승인 거절 {err.code}: {err.message}") from None
        # 이전 시도가 승인까지 끝냈는데 응답만 못 받은 경우다. 실제 결제가 이 주문·금액과 같을 때만 성공으로 본다
        payment = lookup(payment_key, order_id=order_id, error_cls=PaymentDeclined)
        if payment.get("orderId") != order_id or int(payment.get("totalAmount", -1)) != amount:
            _log(op="confirm", orderId=order_id, code="ALREADY_PROCESSED_MISMATCH")
            raise PaymentDeclined(f"이미 처리된 결제가 이 주문과 맞지 않는다: {order_id}") from None
        _log(op="confirm", orderId=order_id, code="ALREADY_PROCESSED_PAYMENT", message="이전 승인을 그대로 쓴다")

    if payment.get("status") != "DONE":
        # 가상계좌(WAITING_FOR_DEPOSIT) 등은 즉시 확정할 수 없다. 입금 전 가상계좌는 기한이 지나면 저절로 만료된다
        _log(op="confirm", orderId=order_id, code="NOT_DONE", message=str(payment.get("status")))
        raise PaymentDeclined(f"승인 상태가 DONE이 아니다: {payment.get('status')}")
    if int(payment.get("totalAmount", amount)) != amount:
        _log(op="confirm", orderId=order_id, code="AMOUNT_DIFFERS")
        raise PaymentDeclined(f"승인 금액이 주문 금액과 다르다: {order_id}")
    _log(op="confirm", orderId=order_id, code="DONE", message=str(payment.get("method")))
    return _approval(payment, amount)


def lookup(payment_key, *, order_id=None, error_cls=PaymentDeclined):
    """결제 단건 조회(GET /v1/payments/{paymentKey}). 승인 결과가 불확실할 때 실제 상태를 확인한다."""
    try:
        return _request("lookup", "GET", _payment_path(payment_key), None, order_id=order_id,
                        not_configured=error_cls)
    except _TossError as err:
        if err.code in ("NOT_FOUND_PAYMENT", "NOT_FOUND_PAYMENT_SESSION"):
            return {}  # 토스에 결제가 없다 = 돈이 빠지지 않았다
        raise error_cls(f"결제 조회 실패 {err.code}: {err.message}") from None


def cancel(payment_key, amount, reason, *, mock, simulate=None, idempotency_key=None, order_id=None):
    """승인된 결제 전액 취소(환불)."""
    if mock:
        if simulate == "fail":
            raise RefundFailed(f"PG 환불 실패: {payment_key}")
        return {"canceledAmount": amount, "cancelReason": reason, "canceledAt": int(time.time() * 1000)}

    try:
        payment = _request("cancel", "POST", _payment_path(payment_key, "/cancel"),
                           {"cancelReason": (reason or "주문 취소")[:200]},
                           order_id=order_id, idempotency_key=idempotency_key or f"cancel-{payment_key}",
                           not_configured=RefundFailed)
    except _TossError as err:
        if err.code == "ALREADY_CANCELED_PAYMENT":
            # 이전 시도가 이미 취소했다. 환불은 끝난 상태이므로 성공으로 본다
            return {"canceledAmount": amount, "cancelReason": reason, "canceledAt": int(time.time() * 1000)}
        raise RefundFailed(f"PG 환불 거절 {err.code}: {err.message}") from None
    cancels = payment.get("cancels") or [{}]
    _log(op="cancel", orderId=order_id, code=str(payment.get("status")))
    return {"canceledAmount": amount, "cancelReason": reason,
            "canceledAt": _to_ms(cancels[-1].get("canceledAt")), "status": payment.get("status")}
