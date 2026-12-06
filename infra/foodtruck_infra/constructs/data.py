"""DynamoDB 테이블. 주문 테이블만 Streams를 켜서 이벤트 버스로 상태 변경을 내보낸다."""
from aws_cdk import RemovalPolicy, aws_dynamodb as ddb
from constructs import Construct

S, N = ddb.AttributeType.STRING, ddb.AttributeType.NUMBER


class Data(Construct):
    def __init__(self, scope: Construct, construct_id: str) -> None:
        super().__init__(scope, construct_id)

        def table(name, sort_key=False, **extra):
            return ddb.TableV2(
                self, name,
                partition_key=ddb.Attribute(name="pk", type=S),
                sort_key=ddb.Attribute(name="sk", type=S) if sort_key else None,
                billing=ddb.Billing.on_demand(),
                removal_policy=RemovalPolicy.DESTROY,
                **extra,
            )

        # 주문·결제·알림은 expiresAt(기본 30일)이 지나면 TTL로 지운다. TTL 삭제는 Streams에 REMOVE로 오지만
        # 파이프 필터가 NewImage.status가 있는 변경만 통과시키므로 알림이 생기지 않는다
        self.orders = table(
            "Orders",
            dynamo_stream=ddb.StreamViewType.NEW_AND_OLD_IMAGES,
            time_to_live_attribute="expiresAt",
            global_secondary_indexes=[
                # 내 주문(고객 sub)과 트럭별 주문(사업자 보드)을 최신순으로 읽는다
                ddb.GlobalSecondaryIndexPropsV2(index_name="byCustomer",
                                                partition_key=ddb.Attribute(name="customerId", type=S),
                                                sort_key=ddb.Attribute(name="createdAt", type=N)),
                ddb.GlobalSecondaryIndexPropsV2(index_name="byTruck",
                                                partition_key=ddb.Attribute(name="truckId", type=S),
                                                sort_key=ddb.Attribute(name="createdAt", type=N)),
            ],
        )
        # 트럭 목록(pk=TRUCKS, sk=TRUCK#id), 메뉴(pk=TRUCK#id, sk=MENU#id), 예약(sk=RESERVATION#orderId),
        # 픽업 번호 카운터(sk=PICKUP#YYYYMMDD)를 한 테이블에 둔다
        self.inventory = table("Inventory", sort_key=True)
        self.payments = table("Payments", time_to_live_attribute="expiresAt")
        self.idempotency = table("Idempotency", time_to_live_attribute="ttl")
        self.notifications = table("Notifications", sort_key=True, time_to_live_attribute="expiresAt")
        # 전화번호 전용. 스트림을 켜지 않아 이벤트 버스로 개인정보가 나가지 않는다
        self.contacts = table("Contacts", time_to_live_attribute="expiresAt")

    @property
    def env(self) -> dict:
        return {
            "ORDERS_TABLE": self.orders.table_name,
            "INVENTORY_TABLE": self.inventory.table_name,
            "PAYMENTS_TABLE": self.payments.table_name,
            "IDEMPOTENCY_TABLE": self.idempotency.table_name,
            "NOTIFICATIONS_TABLE": self.notifications.table_name,
            "CONTACTS_TABLE": self.contacts.table_name,
            "RETENTION_DAYS": "30",
        }
