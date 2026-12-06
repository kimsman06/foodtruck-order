"""WebSocket 연결 테이블 도우미. ws_handler($connect/$disconnect)와 notify가 함께 쓴다.

항목 두 종류:
- 대상 항목 pk=`USER#{sub}` | `TRUCK#{truckId}` | `ADMIN`, sk=connectionId → "이 대상에게 보낼 연결" 조회
- 연결 항목 pk=`CONN#{connectionId}`, sk=`META`, targets=[...] → 끊길 때 대상 항목을 강한 일관성으로 찾아 지운다
  (GSI는 최종 일관성이라 연결 직후 끊기면 놓칠 수 있다)
"""
import os
import time

import boto3
from boto3.dynamodb.conditions import Key

CONNECTIONS = boto3.resource("dynamodb").Table(os.environ.get("CONNECTIONS_TABLE", "connections"))
# API Gateway WebSocket 연결은 최대 2시간이다. $disconnect가 빠져도(드물게 생긴다) TTL로 정리된다
CONNECTION_TTL_SECONDS = 3 * 3600
META = "META"


def targets_for(sub: str, groups: list[str], truck_id: str | None) -> list[str]:
    targets = [f"USER#{sub}"]
    if truck_id and ({"owners", "admins"} & set(groups)):
        targets.append(f"TRUCK#{truck_id}")
    if "admins" in groups:
        targets.append("ADMIN")
    return targets


def register(connection_id: str, targets: list[str]) -> None:
    expires = int(time.time()) + CONNECTION_TTL_SECONDS
    with CONNECTIONS.batch_writer() as batch:
        batch.put_item(Item={"pk": f"CONN#{connection_id}", "sk": META, "targets": targets, "expiresAt": expires})
        for target in targets:
            batch.put_item(Item={"pk": target, "sk": connection_id, "expiresAt": expires})


def unregister(connection_id: str) -> None:
    meta = CONNECTIONS.get_item(Key={"pk": f"CONN#{connection_id}", "sk": META}, ConsistentRead=True).get("Item")
    with CONNECTIONS.batch_writer() as batch:
        for target in (meta or {}).get("targets", []):
            batch.delete_item(Key={"pk": target, "sk": connection_id})
        batch.delete_item(Key={"pk": f"CONN#{connection_id}", "sk": META})


def connections_for(target: str) -> list[str]:
    ids, kwargs = [], {"KeyConditionExpression": Key("pk").eq(target), "ProjectionExpression": "sk"}
    while True:
        page = CONNECTIONS.query(**kwargs)
        ids.extend(item["sk"] for item in page.get("Items", []))
        if "LastEvaluatedKey" not in page:
            return ids
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
