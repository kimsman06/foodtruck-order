"""GET/PUT /api/trucks/{truckId}/menus/{menuId}: 메뉴 한 개 조회(공개)와 사업자의 메뉴·가격·재고 설정."""
from api_util import ApiError, handle, json_body, menu_view, path_param, public_response, require_caller
from common import INVENTORY, caller, menu_key, owns_truck, response


def _int(value):
    if isinstance(value, bool):
        return -1
    try:
        return int(value)
    except (TypeError, ValueError):
        return -1


def _put(event, truck_id, menu_id):
    who = require_caller(caller(event))
    if not owns_truck(who, truck_id):
        raise ApiError(403, "FORBIDDEN", "자기 트럭 메뉴만 바꿀 수 있다")
    body = json_body(event)
    stock, price = _int(body.get("stock")), _int(body.get("price"))
    if stock < 0 or price < 0:
        raise ApiError(400, "BAD_REQUEST", "stock과 price(원)는 0 이상의 정수여야 한다")
    names = {"#n": "name"}
    values = {":s": stock, ":p": price, ":id": menu_id}
    # name·imageUrl을 빼고 보내면(재고만 바꿀 때) 기존 값을 지우지 않는다
    sets = ["stock = :s", "price = :p", "menuId = :id"]
    if body.get("name"):
        sets.append("#n = :n")
        values[":n"] = str(body["name"])[:100]
    else:
        sets.append("#n = if_not_exists(#n, :id)")
    if body.get("imageUrl"):
        sets.append("imageUrl = :img")
        values[":img"] = str(body["imageUrl"])[:500]
    item = INVENTORY.update_item(Key=menu_key(truck_id, menu_id), UpdateExpression="SET " + ", ".join(sets),
                                 ExpressionAttributeNames=names, ExpressionAttributeValues=values,
                                 ReturnValues="ALL_NEW")["Attributes"]
    return response(200, menu_view(truck_id, item))


@handle
def handler(event, _ctx):
    truck_id = path_param(event, "truckId")
    menu_id = path_param(event, "menuId")
    if event["httpMethod"] == "PUT":
        return _put(event, truck_id, menu_id)
    item = INVENTORY.get_item(Key=menu_key(truck_id, menu_id), ConsistentRead=True).get("Item")
    if not item:
        raise ApiError(404, "NOT_FOUND", "메뉴가 없다")
    return public_response(200, menu_view(truck_id, item))
