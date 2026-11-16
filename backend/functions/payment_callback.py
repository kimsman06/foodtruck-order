"""POST /orders/{orderId}/payment: PG 결제창 결과를 받아 기다리던 Saga를 진행(성공) 또는 실패시킨다."""
import json

import boto3

from common import ORDERS, order_key, response

sfn = boto3.client("stepfunctions")


def handler(event, _ctx):
    order_id = event["pathParameters"]["orderId"]
    body = json.loads(event.get("body") or "{}")
    order = ORDERS.get_item(Key=order_key(order_id), ConsistentRead=True).get("Item")
    if not order:
        return response(404, {"message": "주문이 없다"})
    if order.get("status") != "PENDING" or order.get("stage") != "AWAITING_PAYMENT" or not order.get("taskToken"):
        return response(409, {"message": "결제 대기 중인 주문이 아니다", "status": order.get("status")})

    try:
        if body.get("result") == "success":
            sfn.send_task_success(
                taskToken=order["taskToken"],
                output=json.dumps({"paymentKey": body.get("paymentKey", f"mock-{order_id}")}),
            )
        else:
            sfn.send_task_failure(taskToken=order["taskToken"], error="PaymentFailed",
                                  cause=body.get("reason", "고객이 결제를 취소했다"))
    except (sfn.exceptions.TaskTimedOut, sfn.exceptions.InvalidToken, sfn.exceptions.TaskDoesNotExist):
        return response(409, {"message": "결제 대기 시간이 지났다"})
    return response(202, {"orderId": order_id, "accepted": True})
