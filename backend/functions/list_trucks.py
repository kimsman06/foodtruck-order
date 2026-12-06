"""GET /api/trucks: 트럭 목록(공개). 트럭은 Inventory 테이블 pk=TRUCKS, sk=TRUCK#{truckId}에 있다."""
from boto3.dynamodb.conditions import Key

from api_util import handle, public_response
from common import INVENTORY


def truck_view(item):
    return {"truckId": item["sk"].split("#", 1)[1], "name": item.get("name"), "location": item.get("location"),
            "waitMinutes": int(item.get("waitMinutes", 0)), "open": bool(item.get("open", False))}


@handle
def handler(_event, _ctx):
    items, start = [], None
    while True:
        page = INVENTORY.query(KeyConditionExpression=Key("pk").eq("TRUCKS") & Key("sk").begins_with("TRUCK#"),
                               **({"ExclusiveStartKey": start} if start else {}))
        items += page["Items"]
        start = page.get("LastEvaluatedKey")
        if not start:
            break
    return public_response(200, {"trucks": [truck_view(i) for i in items]})
