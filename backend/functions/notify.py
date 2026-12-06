"""EventBridge 규칙 대상: 주문 상태가 바뀌면 고객·사업자에게 WebSocket으로 알린다.

EventBridge는 같은 이벤트를 두 번 이상 전달할 수 있으므로, 주문·상태별로 알림 기록 테이블에 한 번만 기록하고
나머지는 중복으로 센다. WebSocket 전송은 처음 기록한 호출만 한다(중복 전달이면 화면에 같은 알림이 두 번 뜨지 않게).

전송은 기록 뒤에 하므로, 전송 중 오류로 이 호출이 실패하면 재시도는 중복으로 처리돼 다시 보내지 않는다.
그래서 전송 오류는 연결 하나든 전체든 로그만 남기고 삼킨다. 클라이언트는 다시 연결할 때 REST로 현재 상태를 읽는다.
로그에는 주문 ID·상태·연결 ID만 남긴다(토큰·전화번호는 이벤트에 없고, 있어도 남기지 않는다).
"""
import os
import time

import boto3
from boto3.dynamodb.types import TypeDeserializer
from botocore.exceptions import ClientError

from common import NOTIFICATIONS, dumps, expires_at, is_conditional_failure
from ws_store import CONNECTIONS, META, connections_for

WS_ENDPOINT = os.environ.get("WS_ENDPOINT", "")  # https://{apiId}.execute-api.{region}.amazonaws.com/prod
_deserializer = TypeDeserializer()
_management = None


class NotifyFailed(Exception):
    pass


def _s(image, name):
    return (image.get(name) or {}).get("S")


def _plain(image):
    return {k: _deserializer.deserialize(v) for k, v in image.items()}


def _client():
    global _management
    if _management is None:
        _management = boto3.client("apigatewaymanagementapi", endpoint_url=WS_ENDPOINT)
    return _management


def _messages(order, at_ms):
    status = order.get("status")
    status_msg = {
        "type": "ORDER_STATUS", "orderId": order.get("orderId"), "truckId": order.get("truckId"),
        "status": status, "pickupNumber": order.get("pickupNumber"), "at": at_ms,
    }
    if order.get("cancelReason"):
        status_msg["cancelReason"] = order["cancelReason"]
    truck_msgs = [status_msg]
    if status == "CONFIRMED":
        # 결제가 끝나 픽업 번호가 붙은 순간이 사업자 보드에 새 주문이 나타나는 시점이다
        truck_msgs.append({"type": "NEW_ORDER", "order": {
            k: order.get(k) for k in
            ("orderId", "truckId", "items", "totalAmount", "orderName", "pickupNumber", "createdAt", "status")}})
    return status_msg, truck_msgs


def _send(connection_id, targets, payload):
    try:
        _client().post_to_connection(ConnectionId=connection_id, Data=payload.encode())
        return True
    except ClientError as err:
        code = err.response.get("Error", {}).get("Code")
        if code == "GoneException" or err.response.get("ResponseMetadata", {}).get("HTTPStatusCode") == 410:
            # $disconnect를 못 받고 끊긴 연결. 다음 알림에서 또 시도하지 않게 지운다
            with CONNECTIONS.batch_writer() as batch:
                for target in targets:
                    batch.delete_item(Key={"pk": target, "sk": connection_id})
                batch.delete_item(Key={"pk": f"CONN#{connection_id}", "sk": META})
        else:
            print({"pushFailed": connection_id, "code": code})
        return False


def push(order, at_ms):
    """고객(USER#customerId), 트럭(TRUCK#truckId), 운영자(ADMIN) 연결로 보낸다. 같은 연결에는 한 번만."""
    status_msg, truck_msgs = _messages(order, at_ms)
    plan: dict[str, dict] = {}  # connectionId → {"targets": [...], "msgs": [...]}
    for target, msgs in ((f"USER#{order.get('customerId')}", [status_msg]),
                         (f"TRUCK#{order.get('truckId')}", truck_msgs),
                         ("ADMIN", truck_msgs)):
        if target.endswith("#None"):
            continue
        for cid in connections_for(target):
            entry = plan.setdefault(cid, {"targets": [], "msgs": []})
            entry["targets"].append(target)
            entry["msgs"].extend(m for m in msgs if m not in entry["msgs"])

    sent = 0
    for cid, entry in plan.items():
        for msg in entry["msgs"]:
            if not _send(cid, entry["targets"], dumps(msg)):
                break
            sent += 1
    return sent


def handler(event, _ctx):
    record = event["detail"]["dynamodb"]
    new, old = record.get("NewImage", {}), record.get("OldImage", {})
    new_status, old_status = _s(new, "status"), _s(old, "status")
    if new_status == old_status:
        # 작업 토큰 저장처럼 상태가 그대로인 변경은 알릴 필요가 없다
        return {"ignored": True}

    order_id = _s(new, "orderId")
    flags = (new.get("testFlags") or {}).get("M", {})
    if _s(flags, "notify") == "fail":
        raise NotifyFailed(f"알림 전송 실패(장애 주입): {order_id}")

    try:
        NOTIFICATIONS.put_item(
            Item={"pk": order_id, "sk": new_status, "delivered": 1, "eventId": event.get("id"),
                  "expiresAt": expires_at()},
            ConditionExpression="attribute_not_exists(pk)",
        )
    except ClientError as err:
        if not is_conditional_failure(err):
            raise
        NOTIFICATIONS.update_item(Key={"pk": order_id, "sk": new_status}, UpdateExpression="ADD duplicates :one",
                                  ExpressionAttributeValues={":one": 1})
        return {"duplicate": True}

    sent = 0
    if WS_ENDPOINT:
        approx = record.get("ApproximateCreationDateTime")
        # DynamoDB Streams는 초 단위로 준다. 밀리초 정밀도로 켜진 경우도 받아 둔다
        at_ms = int(time.time() * 1000) if not approx else int(float(approx) * (1 if float(approx) > 1e12 else 1000))
        try:
            sent = push(_plain(new), at_ms)
        except Exception as err:  # noqa: BLE001 - 기록은 끝났으므로 전송 실패로 재시도를 부르지 않는다
            print({"pushError": order_id, "status": new_status, "error": type(err).__name__})
    return {"notified": new_status, "sent": sent}
