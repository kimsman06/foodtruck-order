"""EventBridge 규칙 대상: 주문 상태가 바뀌면 고객·사업자에게 알린다.

검증 단계에서는 WebSocket 전송 대신 알림 기록 테이블에 남긴다. 이벤트에 전화번호가 들어 있어도 로그로 남기지 않는다. EventBridge는 같은 이벤트를
두 번 이상 전달할 수 있으므로, 주문·상태별로 한 번만 기록하고 나머지는 중복으로 센다.
"""
from botocore.exceptions import ClientError

from common import NOTIFICATIONS, expires_at, is_conditional_failure


class NotifyFailed(Exception):
    pass


def _s(image, name):
    return (image.get(name) or {}).get("S")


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
    return {"notified": new_status}
