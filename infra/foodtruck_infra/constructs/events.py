"""주문 이후 처리의 출발점: 주문 테이블 Streams → EventBridge Pipes → 주문 이벤트 버스."""
import json

from aws_cdk import aws_dynamodb as ddb, aws_events as events, aws_iam as iam, aws_pipes as pipes
from constructs import Construct

EVENT_SOURCE = "foodtruck.orders"
DETAIL_TYPE = "OrderStatusChanged"


class OrderEvents(Construct):
    """이벤트 detail은 DynamoDB 스트림 레코드 그대로다(detail.dynamodb.NewImage/OldImage)."""

    def __init__(self, scope: Construct, construct_id: str, *, orders: ddb.TableV2) -> None:
        super().__init__(scope, construct_id)
        self.bus = events.EventBus(self, "OrderEventBus")
        pipe_role = iam.Role(self, "OrdersPipeRole", assumed_by=iam.ServicePrincipal("pipes.amazonaws.com"))
        orders.grant_stream_read(pipe_role)
        self.bus.grant_put_events_to(pipe_role)
        pipes.CfnPipe(
            self, "OrdersStreamPipe",
            role_arn=pipe_role.role_arn,
            source=orders.table_stream_arn,
            source_parameters=pipes.CfnPipe.PipeSourceParametersProperty(
                dynamo_db_stream_parameters=pipes.CfnPipe.PipeSourceDynamoDBStreamParametersProperty(
                    starting_position="LATEST", batch_size=1, maximum_retry_attempts=10,
                ),
                filter_criteria=pipes.CfnPipe.FilterCriteriaProperty(filters=[
                    pipes.CfnPipe.FilterProperty(pattern=json.dumps(
                        {"dynamodb": {"NewImage": {"status": {"S": [{"exists": True}]}}}}
                    )),
                ]),
            ),
            target=self.bus.event_bus_arn,
            target_parameters=pipes.CfnPipe.PipeTargetParametersProperty(
                event_bridge_event_bus_parameters=pipes.CfnPipe.PipeTargetEventBridgeEventBusParametersProperty(
                    detail_type=DETAIL_TYPE, source=EVENT_SOURCE,
                ),
            ),
        )
