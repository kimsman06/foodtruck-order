"""WebSocket $connect Lambda 권한 부여자. `?token=<ID 토큰>`을 검증하고 호출자 정보를 context로 넘긴다.

브라우저 WebSocket은 헤더를 붙일 수 없어 토큰을 쿼리 문자열로 받는다. 그래서 토큰·쿼리 문자열은 로그에 남기지 않는다.
운영자(admins)는 `&truckId=...`를 붙여 아무 트럭의 주문 보드를 볼 수 있다(검증 스크립트·지원용).
"""
import os

from jwt_verify import InvalidToken, verify_id_token

REGION = os.environ.get("AWS_REGION", "ap-northeast-2")
USER_POOL_ID = os.environ.get("USER_POOL_ID", "")
CLIENT_ID = os.environ.get("USER_POOL_CLIENT_ID", "")


def _policy(effect, resource, context=None):
    out = {
        "principalId": (context or {}).get("sub", "anonymous"),
        "policyDocument": {"Version": "2012-10-17", "Statement": [
            {"Action": "execute-api:Invoke", "Effect": effect, "Resource": resource}]},
    }
    if context:
        out["context"] = context  # 값은 문자열·숫자·불리언만 된다
    return out


def handler(event, _ctx):
    params = event.get("queryStringParameters") or {}
    token = params.get("token") or ""
    try:
        claims = verify_id_token(token, region=REGION, user_pool_id=USER_POOL_ID, client_id=CLIENT_ID)
    except InvalidToken as err:
        # 이유만 남긴다. 토큰 내용은 남기지 않는다
        print({"denied": str(err)})
        return _policy("Deny", event["methodArn"])

    groups = [str(g) for g in claims.get("cognito:groups") or []]
    truck_id = claims.get("custom:truckId") or ""
    if "admins" in groups and params.get("truckId"):
        truck_id = params["truckId"]
    if not ({"owners", "admins"} & set(groups)):
        truck_id = ""  # 고객이 custom:truckId를 가졌더라도 트럭 주문을 받지 않는다
    return _policy("Allow", event["methodArn"], {"sub": claims["sub"], "groups": ",".join(groups), "truckId": truck_id})
