"""POST /api/orders/{orderId}/payment: 토스 결제위젯 결과를 받아 기다리던 Saga를 깨운다.

여기서는 금액을 판단하지 않는다. 결제창이 알려 준 amount와 paymentKey를 그대로 Saga에 넘기고,
금액 검증과 승인은 결제 단계(process_payment)가 주문 금액과 비교해 한다.
주문한 고객(또는 운영자)만 부를 수 있다. 남의 주문 결제를 실패로 보내 취소시키지 못하게 한다.
"""
import json

import boto3

from api_util import ApiError, handle, json_body, path_param, require_caller
from common import ORDERS, caller, is_admin, order_key, response

sfn = boto3.client("stepfunctions")
# 고객이 결제창을 닫거나 취소한 경우의 토스 오류 코드. 결제 실패와 구분해 취소 사유를 남긴다
CANCEL_CODES = {"PAY_PROCESS_CANCELED", "USER_CANCEL"}


@handle
def handler(event, _ctx):
    who = require_caller(caller(event))
    order_id = path_param(event, "orderId")
    body = json_body(event)
    result = body.get("result")
    if result not in ("success", "fail"):
        raise ApiError(400, "BAD_REQUEST", 'result는 "success" 또는 "fail"이어야 한다')
    if result == "success":
        try:
            amount = int(body["amount"])
            payment_key = str(body["paymentKey"])
        except (KeyError, TypeError, ValueError):
            raise ApiError(400, "BAD_REQUEST", "결제 성공 시 amount와 paymentKey가 필요하다")
        if amount < 0 or not payment_key or len(payment_key) > 200:
            raise ApiError(400, "BAD_REQUEST", "amount와 paymentKey를 확인한다")

    order = ORDERS.get_item(Key=order_key(order_id), ConsistentRead=True).get("Item")
    if not order:
        raise ApiError(404, "NOT_FOUND", "주문이 없다")
    if order.get("customerId") != who["sub"] and not is_admin(who):
        raise ApiError(403, "FORBIDDEN", "주문한 고객만 결제 결과를 보낼 수 있다")
    if order.get("status") != "AWAITING_PAYMENT" or not order.get("taskToken"):
        raise ApiError(409, "NOT_AWAITING_PAYMENT", "결제 대기 중인 주문이 아니다", status=order.get("status"))

    try:
        if result == "success":
            sfn.send_task_success(taskToken=order["taskToken"],
                                  output=json.dumps({"paymentKey": payment_key, "amount": amount}))
        else:
            # 코드 없이 오면 취소로 단정하지 않고 결제 실패로 본다
            code = str(body.get("code") or "UNKNOWN")[:64]
            message = str(body.get("message") or "결제에 실패했다")
            sfn.send_task_failure(taskToken=order["taskToken"],
                                  error="PaymentCanceled" if code in CANCEL_CODES else "PaymentFailed",
                                  cause=f"{code}: {message}"[:200])
    except (sfn.exceptions.TaskTimedOut, sfn.exceptions.InvalidToken, sfn.exceptions.TaskDoesNotExist):
        raise ApiError(409, "NOT_AWAITING_PAYMENT", "결제 대기 시간이 지났거나 이미 처리된 결제다")
    return response(202, {"orderId": order_id, "status": order["status"]})
