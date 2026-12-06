"""pg.py 오프라인 확인. AWS·토스를 부르지 않고 boto3와 urlopen을 가짜로 바꿔 요청 모양과 오류 대응을 본다.

실행: python3 -m unittest tests/test_pg_offline.py
"""
import base64
import io
import json
import os
import sys
import types
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

FAKE_KEY = "test_sk_" + "x" * 16  # 진짜 키가 아닌 형식만 맞춘 값


class _FakeSecrets:
    value = FAKE_KEY
    calls = 0

    def get_secret_value(self, SecretId):
        _FakeSecrets.calls += 1
        return {"SecretString": _FakeSecrets.value}


sys.modules.setdefault("boto3", types.SimpleNamespace(client=lambda name: _FakeSecrets()))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "functions"))
os.environ["TOSS_SECRET_ID"] = "foodtruck/toss-secret-key"
import pg  # noqa: E402


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def ok(body):
    return _Resp(json.dumps(body).encode())


def http_error(status, code, message="m"):
    return urllib.error.HTTPError("u", status, "err", {}, io.BytesIO(json.dumps({"code": code, "message": message}).encode()))


DONE = {"paymentKey": "pk_1", "orderId": "order-1", "totalAmount": 15000, "status": "DONE",
        "method": "카드", "approvedAt": "2026-12-06T12:00:00+09:00", "card": {"number": "1234****"}}


class PgOfflineTest(unittest.TestCase):
    def setUp(self):
        pg._secret_cache.update(value=None, at=0.0)
        _FakeSecrets.value = FAKE_KEY
        self.requests = []
        self.replies = []

        def fake_urlopen(req, timeout):
            self.requests.append(req)
            self.assertEqual(timeout, pg.TIMEOUT_SECONDS)
            reply = self.replies.pop(0)
            if isinstance(reply, BaseException):
                raise reply
            return reply

        for patcher in (mock.patch("urllib.request.urlopen", fake_urlopen), mock.patch("builtins.print")):
            self.printed = patcher.start()
            self.addCleanup(patcher.stop)

    def test_confirm_request_shape(self):
        self.replies = [ok(DONE)]
        result = pg.approve("order-1", "pk_1", 15000, mock=False)
        req = self.requests[0]
        self.assertEqual(req.full_url, "https://api.tosspayments.com/v1/payments/confirm")
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(json.loads(req.data), {"paymentKey": "pk_1", "orderId": "order-1", "amount": 15000})
        headers = {k.lower(): v for k, v in req.header_items()}
        self.assertEqual(headers["authorization"], "Basic " + base64.b64encode(f"{FAKE_KEY}:".encode()).decode())
        self.assertEqual(headers["content-type"], "application/json")
        self.assertEqual(headers["idempotency-key"], "confirm-order-1")
        self.assertEqual(result["method"], "카드")
        self.assertEqual(result["status"], "DONE")
        self.assertNotIn("card", result)
        logged = " ".join(str(c) for c in self.printed.call_args_list)
        self.assertNotIn(FAKE_KEY, logged)
        self.assertNotIn("Basic", logged)

    def test_already_processed_with_same_amount_is_success(self):
        self.replies = [http_error(400, "ALREADY_PROCESSED_PAYMENT"), ok(DONE)]
        result = pg.approve("order-1", "pk_1", 15000, mock=False)
        self.assertEqual(result["status"], "DONE")
        self.assertEqual(self.requests[1].full_url, "https://api.tosspayments.com/v1/payments/pk_1")
        self.assertEqual(self.requests[1].get_method(), "GET")

    def test_already_processed_with_other_amount_is_declined(self):
        self.replies = [http_error(400, "ALREADY_PROCESSED_PAYMENT"), ok({**DONE, "totalAmount": 9000})]
        with self.assertRaises(pg.PaymentDeclined):
            pg.approve("order-1", "pk_1", 15000, mock=False)

    def test_business_error_is_declined(self):
        self.replies = [http_error(403, "REJECT_CARD_PAYMENT")]
        with self.assertRaises(pg.PaymentDeclined):
            pg.approve("order-1", "pk_1", 15000, mock=False)

    def test_server_error_and_timeout_are_unavailable(self):
        self.replies = [http_error(500, "FAILED_INTERNAL_SYSTEM_PROCESSING")]
        with self.assertRaises(pg.PgUnavailable):
            pg.approve("order-1", "pk_1", 15000, mock=False)
        self.replies = [TimeoutError()]
        with self.assertRaises(pg.PgUnavailable):
            pg.approve("order-1", "pk_1", 15000, mock=False)
        self.replies = [urllib.error.URLError("dns")]
        with self.assertRaises(pg.PgUnavailable):
            pg.cancel("pk_1", 15000, "r", mock=False)

    def test_placeholder_secret_is_not_configured(self):
        _FakeSecrets.value = "Ab3dEf6hIj9kLm2nOp5qRs8tUv1wXy4z"
        with self.assertRaises(pg.PaymentDeclined):
            pg.approve("order-1", "pk_1", 15000, mock=False)
        with self.assertRaises(pg.RefundFailed):
            pg.cancel("pk_1", 15000, "r", mock=False)
        self.assertEqual(self.requests, [])

    def test_secret_is_cached(self):
        before = _FakeSecrets.calls
        self.replies = [ok(DONE), ok(DONE)]
        pg.approve("order-1", "pk_1", 15000, mock=False)
        pg.approve("order-1", "pk_1", 15000, mock=False)
        self.assertEqual(_FakeSecrets.calls - before, 1)

    def test_cancel_request_and_errors(self):
        self.replies = [ok({"status": "CANCELED", "cancels": [{"canceledAt": "2026-12-06T12:01:00+09:00"}]})]
        pg.cancel("pk_1", 15000, "주문 취소: PaymentDeclined", mock=False, idempotency_key="cancel-order-1")
        req = self.requests[0]
        self.assertEqual(req.full_url, "https://api.tosspayments.com/v1/payments/pk_1/cancel")
        self.assertEqual(json.loads(req.data), {"cancelReason": "주문 취소: PaymentDeclined"})
        self.assertEqual(dict(req.header_items())["Idempotency-key"], "cancel-order-1")
        self.replies = [http_error(400, "ALREADY_CANCELED_PAYMENT")]
        pg.cancel("pk_1", 15000, "r", mock=False)
        self.replies = [http_error(403, "NOT_CANCELABLE_PAYMENT")]
        with self.assertRaises(pg.RefundFailed):
            pg.cancel("pk_1", 15000, "r", mock=False)

    def test_mock_path_unchanged(self):
        self.assertEqual(pg.approve("o", "k", 100, mock=True)["approvedAmount"], 100)
        with self.assertRaises(pg.PaymentDeclined):
            pg.approve("o", "k", 100, mock=True, simulate="fail")
        with self.assertRaises(pg.RefundFailed):
            pg.cancel("k", 100, "r", mock=True, simulate="fail")
        self.assertEqual(self.requests, [])


if __name__ == "__main__":
    unittest.main()
