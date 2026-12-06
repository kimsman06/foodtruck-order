"""REST 핸들러들이 함께 쓰는 요청 해석 도우미. common.py는 통합 세션 담당이라 API 전용 도우미는 여기에 둔다."""
import hashlib
import json

from common import response


class ApiError(Exception):
    """핸들러 안에서 던지면 handle()이 {"code","message"} 응답으로 바꾼다.

    앞의 세 인자는 위치 전용이다. 덧붙일 필드에 status(주문 상태)를 써도 HTTP 상태와 겹치지 않게 한다.
    """

    def __init__(self, http_status, code, message, /, **extra):
        super().__init__(message)
        self.http_status, self.code, self.message, self.extra = http_status, code, message, extra


def header(event, name):
    # API Gateway는 헤더 대소문자를 클라이언트가 보낸 그대로 넘긴다
    headers = event.get("headers") or {}
    return next((v for k, v in headers.items() if k.lower() == name.lower()), None)


def path_param(event, name):
    return (event.get("pathParameters") or {}).get(name)


def query_param(event, name):
    return (event.get("queryStringParameters") or {}).get(name)


def json_body(event):
    try:
        body = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError:
        raise ApiError(400, "BAD_REQUEST", "본문이 JSON 형식이 아니다")
    if not isinstance(body, dict):
        raise ApiError(400, "BAD_REQUEST", "본문은 JSON 객체여야 한다")
    return body


def require_caller(who):
    # 권한 부여자가 붙은 경로라 보통은 여기까지 오지 않지만, 경로 설정 실수에 대비해 한 번 더 막는다
    if not who:
        raise ApiError(401, "UNAUTHORIZED", "로그인이 필요하다")
    return who


def public_response(status, body):
    # 공개 조회는 CloudFront가 몇 초 캐시해도 된다(PLAN: 캐시 5초)
    res = response(status, body)
    res["headers"]["Cache-Control"] = "public, max-age=5"
    return res


def customer_key(sub):
    """토스 customerKey(2~50자, 영문·숫자·-_=.@). 토스는 유추 가능한 값을 피하라고 하므로 sub를 해시해 쓴다."""
    return "cus_" + hashlib.sha256(sub.encode()).hexdigest()[:40]


def public_order(order):
    """조회 응답용 주문. 계약(docs/PLAN.md)에 있는 필드만 내보낸다.

    고객 ID, testFlags, 작업 토큰, Saga 내부 단계 같은 내부 필드는 목록·사업자 응답으로 새지 않게 허용 목록으로 거른다.
    결제 마감 시각과 customerKey는 결제를 이어 할 고객에게만 필요하므로 get_order가 주문한 고객에게만 붙인다.
    """
    return {k: order[k] for k in PUBLIC_ORDER_FIELDS if k in order}


PUBLIC_ORDER_FIELDS = ("orderId", "truckId", "orderName", "items", "totalAmount", "status", "createdAt",
                       "pickupNumber", "cancelReason")


def menu_view(truck_id, item):
    menu_id = item["sk"].split("#", 1)[1] if "sk" in item else item.get("menuId")
    stock = int(item.get("stock", 0))
    return {"truckId": truck_id, "menuId": menu_id, "name": item.get("name", menu_id), "price": item.get("price"),
            "stock": stock, "soldOut": stock <= 0, "imageUrl": item.get("imageUrl")}


def handle(fn):
    """ApiError를 오류 응답으로 바꾸는 데코레이터."""

    def wrapper(event, ctx):
        try:
            return fn(event, ctx)
        except ApiError as err:
            # common.error는 status 키워드를 받을 수 없어 같은 형식으로 직접 만든다
            return response(err.http_status, {**err.extra, "code": err.code, "message": err.message})

    return wrapper
