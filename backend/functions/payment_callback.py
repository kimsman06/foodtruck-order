"""POST /orders/{orderId}/payment: PG 결제창 결과를 받아 기다리던 Saga를 깨운다.

여기서는 금액을 판단하지 않는다. PG가 알려 준 amount와 paymentKey를 그대로 Saga에 넘기고,
금액 검증과 승인은 결제 단계(process_payment)가 주문 금액과 비교해 한다.
"""
import json

import boto3

from common import ORDERS, order_key, response

sfn = boto3.client("stepfunctions")


def handler(event, _ctx):
    order_id = event["pathParameters"]["orderId"]
    try:
        body = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError:
        return response(400, {"message": "본문이 JSON 형식이 아니다"})

    success = body.get("result") == "success"
    if success:
        try:
            amount = int(body["amount"])
            payment_key = str(body["paymentKey"])
        except (KeyError, TypeError, ValueError):
            return response(400, {"message": "결제 성공 시 amount와 paymentKey가 필요하다"})
        if amount < 0 or not payment_key:
            return response(400, {"message": "amount와 paymentKey를 확인한다"})

    order = ORDERS.get_item(Key=order_key(order_id), ConsistentRead=True).get("Item")
    if not order:
        return response(404, {"message": "주문이 없다"})
    if order.get("status") != "PENDING" or order.get("stage") != "AWAITING_PAYMENT" or not order.get("taskToken"):
        return response(409, {"message": "결제 대기 중인 주문이 아니다", "status": order.get("status")})

    try:
        if success:
            sfn.send_task_success(taskToken=order["taskToken"],
                                  output=json.dumps({"paymentKey": payment_key, "amount": amount}))
        else:
            sfn.send_task_failure(taskToken=order["taskToken"], error="PaymentFailed",
                                  cause=str(body.get("reason", "고객이 결제를 취소했다"))[:200])
    except (sfn.exceptions.TaskTimedOut, sfn.exceptions.InvalidToken, sfn.exceptions.TaskDoesNotExist):
        return response(409, {"message": "결제 대기 시간이 지났거나 이미 처리된 결제다"})
    return response(202, {"orderId": order_id, "accepted": True})
