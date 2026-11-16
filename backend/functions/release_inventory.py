"""보상 단계: 예약 기록이 남아 있을 때만 재고를 되돌리고 기록을 지운다. 여러 번 실행돼도 결과가 같다."""
import os

from botocore.exceptions import ClientError

from common import INVENTORY, client, menu_key, reservation_key

TABLE = os.environ.get("INVENTORY_TABLE", "inventory")


def _key(k):
    return {name: {"S": value} for name, value in k.items()}


def handler(event, _ctx):
    order_id, truck_id = event["orderId"], event["truckId"]
    res_key = reservation_key(truck_id, order_id)
    reservation = INVENTORY.get_item(Key=res_key, ConsistentRead=True).get("Item")
    if not reservation:
        return {**event, "release": "NOTHING_TO_RELEASE"}

    tx = [{
        "Update": {
            "TableName": TABLE,
            "Key": _key(menu_key(truck_id, i["menuId"])),
            "UpdateExpression": "SET stock = stock + :q",
            "ExpressionAttributeValues": {":q": {"N": str(int(i["qty"]))}},
        }
    } for i in reservation["items"]]
    # 예약 기록 삭제를 같은 트랜잭션에 넣어, 동시에 두 번 실행돼도 재고는 한 번만 늘어난다
    tx.append({"Delete": {"TableName": TABLE, "Key": _key(res_key), "ConditionExpression": "attribute_exists(pk)"}})
    try:
        client.transact_write_items(TransactItems=tx)
    except ClientError as err:
        codes = [r.get("Code") for r in err.response.get("CancellationReasons", [])]
        if codes and codes[-1] == "ConditionalCheckFailed":
            return {**event, "release": "ALREADY_RELEASED"}
        raise
    return {**event, "release": "RELEASED"}
