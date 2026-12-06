"""GET /api/me/orders: 로그인한 고객의 주문을 최신순으로 돌려준다(GSI byCustomer)."""
from boto3.dynamodb.conditions import Key

from api_util import handle, public_order, require_caller
from common import ORDERS, caller, response

LIMIT = 50


@handle
def handler(event, _ctx):
    who = require_caller(caller(event))
    items = ORDERS.query(IndexName="byCustomer", KeyConditionExpression=Key("customerId").eq(who["sub"]),
                         ScanIndexForward=False, Limit=LIMIT)["Items"]
    return response(200, {"orders": [public_order(o) for o in items]})
