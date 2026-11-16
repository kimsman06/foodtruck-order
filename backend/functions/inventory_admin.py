"""GET/PUT /trucks/{truckId}/menus/{menuId}: 사업자의 메뉴 가격·재고 조회와 설정."""
import json

from common import INVENTORY, menu_key, response


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return -1


def handler(event, _ctx):
    truck_id = event["pathParameters"]["truckId"]
    menu_id = event["pathParameters"]["menuId"]
    if event["httpMethod"] == "PUT":
        try:
            body = json.loads(event.get("body") or "{}")
        except json.JSONDecodeError:
            return response(400, {"message": "본문이 JSON 형식이 아니다"})
        stock, price = _int(body.get("stock")), _int(body.get("price"))
        if stock < 0 or price < 0:
            return response(400, {"message": "stock과 price(원)는 0 이상의 정수여야 한다"})
        INVENTORY.put_item(Item={**menu_key(truck_id, menu_id), "name": body.get("name", menu_id),
                                 "stock": stock, "price": price})
        return response(200, {"truckId": truck_id, "menuId": menu_id, "stock": stock, "price": price})

    item = INVENTORY.get_item(Key=menu_key(truck_id, menu_id), ConsistentRead=True).get("Item")
    if not item:
        return response(404, {"message": "메뉴가 없다"})
    return response(200, {"truckId": truck_id, "menuId": menu_id, "name": item.get("name", menu_id),
                          "stock": item["stock"], "price": item.get("price")})
