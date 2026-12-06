"""GET /api/trucks/{truckId}/menus: 트럭 정보와 메뉴 목록(공개). 재고가 0 이하면 soldOut으로 표시한다."""
from boto3.dynamodb.conditions import Key

from api_util import ApiError, handle, menu_view, path_param, public_response
from common import INVENTORY
from list_trucks import truck_view


@handle
def handler(event, _ctx):
    truck_id = path_param(event, "truckId")
    truck = INVENTORY.get_item(Key={"pk": "TRUCKS", "sk": f"TRUCK#{truck_id}"}).get("Item")
    # 한 트럭의 메뉴는 수십 개 수준이라 한 페이지(1MB)를 넘지 않는다
    menus = INVENTORY.query(KeyConditionExpression=Key("pk").eq(f"TRUCK#{truck_id}") & Key("sk").begins_with("MENU#"))["Items"]
    if not truck and not menus:
        raise ApiError(404, "NOT_FOUND", "트럭이 없다")
    return public_response(200, {
        # 검증 스크립트처럼 트럭 항목 없이 메뉴만 만든 경우에도 화면이 깨지지 않게 최소 정보를 채운다
        "truck": truck_view(truck) if truck else {"truckId": truck_id, "name": truck_id, "location": None,
                                                  "waitMinutes": 0, "open": True},
        "menus": [menu_view(truck_id, m) for m in menus],
    })
