"""Saga 1단계: 주문한 모든 메뉴 재고를 한 트랜잭션으로 차감하고 주문별 예약 기록을 남긴다."""
import os

from botocore.exceptions import ClientError

from common import INVENTORY, client, flag, is_conditional_failure, menu_key, reservation_key

TABLE = os.environ.get("INVENTORY_TABLE", "inventory")


class OutOfStock(Exception):
    pass


class TransactionConflict(Exception):
    pass


class SimulatedTimeout(Exception):
    pass


def _key(k):
    return {name: {"S": value} for name, value in k.items()}


def handler(event, _ctx):
    order_id, truck_id, items = event["orderId"], event["truckId"], event["items"]
    res_key = reservation_key(truck_id, order_id)

    # 재시도로 다시 호출된 경우 이미 남은 예약 기록을 보고 차감을 반복하지 않는다
    if INVENTORY.get_item(Key=res_key, ConsistentRead=True).get("Item"):
        return {**event, "reservation": "ALREADY_RESERVED"}

    tx = [{
        "Update": {
            "TableName": TABLE,
            "Key": _key(menu_key(truck_id, i["menuId"])),
            "UpdateExpression": "SET stock = stock - :q",
            "ConditionExpression": "attribute_exists(sk) AND stock >= :q",
            "ExpressionAttributeValues": {":q": {"N": str(i["qty"])}},
        }
    } for i in items]
    tx.append({
        "Put": {
            "TableName": TABLE,
            "Item": {
                **_key(res_key),
                "orderId": {"S": order_id},
                "items": {"L": [{"M": {"menuId": {"S": i["menuId"]}, "qty": {"N": str(i["qty"])}}} for i in items]},
            },
            "ConditionExpression": "attribute_not_exists(pk)",
        }
    })

    try:
        client.transact_write_items(TransactItems=tx)
    except ClientError as err:
        if err.response["Error"]["Code"] != "TransactionCanceledException":
            raise
        codes = [r.get("Code") for r in err.response.get("CancellationReasons", [])]
        if "TransactionConflict" in codes:
            # 같은 메뉴에 동시 주문이 몰린 경우다. Step Functions Retry로 다시 시도한다
            raise TransactionConflict(order_id)
        if codes[-1] == "ConditionalCheckFailed" and all(c in (None, "None") for c in codes[:-1]):
            return {**event, "reservation": "ALREADY_RESERVED"}
        raise OutOfStock(f"재고 부족: {order_id}")

    if flag(event, "failAfterReserveOnce"):
        # 차감은 끝났지만 응답 전에 시간 초과가 난 상황을 한 번만 흉내 낸다 (T-9)
        try:
            INVENTORY.put_item(Item={"pk": f"FLAG#{order_id}", "sk": "failAfterReserveOnce"},
                               ConditionExpression="attribute_not_exists(pk)")
            raise SimulatedTimeout(order_id)
        except ClientError as err:
            if not is_conditional_failure(err):
                raise

    return {**event, "reservation": "RESERVED"}
