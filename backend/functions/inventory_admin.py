"""GET/PUT /trucks/{truckId}/menus/{menuId}: 사업자의 메뉴 재고 조회와 설정."""
import json

from common import INVENTORY, menu_key, response


def handler(event, _ctx):
    truck_id = event["pathParameters"]["truckId"]
    menu_id = event["pathParameters"]["menuId"]
    if event["httpMethod"] == "PUT":
        body = json.loads(event.get("body") or "{}")
        stock = int(body.get("stock", -1))
        if stock < 0:
            return response(400, {"message": "stock은 0 이상이어야 한다"})
        INVENTORY.put_item(Item={**menu_key(truck_id, menu_id), "name": body.get("name", menu_id), "stock": stock})
        return response(200, {"truckId": truck_id, "menuId": menu_id, "stock": stock})

    item = INVENTORY.get_item(Key=menu_key(truck_id, menu_id), ConsistentRead=True).get("Item")
    if not item:
        return response(404, {"message": "메뉴가 없다"})
    return response(200, {"truckId": truck_id, "menuId": menu_id, "stock": item["stock"]})
