"""WebSocket 경로 처리: $connect는 연결을 대상별로 등록, $disconnect는 지우고, $default는 PING에 PONG만 답한다.

$connect에 도달했다면 권한 부여자가 이미 토큰을 검증했다. 호출자 정보는 requestContext.authorizer에서 읽는다.
"""
import json

from ws_store import register, targets_for, unregister


def handler(event, _ctx):
    ctx = event["requestContext"]
    route, connection_id = ctx["routeKey"], ctx["connectionId"]

    if route == "$connect":
        auth = ctx.get("authorizer") or {}
        groups = [g for g in (auth.get("groups") or "").split(",") if g]
        targets = targets_for(auth["sub"], groups, auth.get("truckId") or None)
        register(connection_id, targets)
        print({"connect": connection_id, "targets": [t.split("#")[0] for t in targets]})
        return {"statusCode": 200}

    if route == "$disconnect":
        unregister(connection_id)
        return {"statusCode": 200}

    # $default: 클라이언트가 유휴 시간 제한(10분)을 넘기지 않으려고 보내는 핑에만 답하고 나머지는 무시한다
    try:
        message = json.loads(event.get("body") or "{}")
    except ValueError:
        message = {}
    if isinstance(message, dict) and message.get("type") == "PING":
        return {"statusCode": 200, "body": json.dumps({"type": "PONG"})}
    return {"statusCode": 200}
