"""[담당: realtime 에이전트] 주문 상태 실시간 알림.

주문 이벤트 버스 → notify(알림 기록 + postToConnection) → WebSocket API(wss://.../prod?token=<ID 토큰>).
$connect는 Lambda 권한 부여자(ws_authorizer)가 Cognito ID 토큰을 검증하고, ws_handler가 연결 테이블에 등록한다.
"""
from aws_cdk import (
    Duration, RemovalPolicy,
    aws_apigatewayv2 as apigwv2,
    aws_apigatewayv2_authorizers as authorizers,
    aws_apigatewayv2_integrations as integrations,
    aws_dynamodb as ddb,
    aws_events as events,
    aws_events_targets as targets,
    aws_lambda_destinations as destinations,
    aws_sqs as sqs,
)
from constructs import Construct

from .auth import Auth
from .base import Functions
from .data import Data
from .events import DETAIL_TYPE, EVENT_SOURCE


class Realtime(Construct):
    def __init__(self, scope: Construct, construct_id: str, *, data: Data, functions: Functions,
                 bus: events.IEventBus, auth: Auth) -> None:
        super().__init__(scope, construct_id)

        # 대상(USER#sub, TRUCK#id, ADMIN)별 연결 + 연결별 대상 목록(CONN#id). 연결은 최대 2시간이라 TTL로 남은 것을 정리한다
        self.connections = ddb.TableV2(
            self, "Connections",
            partition_key=ddb.Attribute(name="pk", type=ddb.AttributeType.STRING),
            sort_key=ddb.Attribute(name="sk", type=ddb.AttributeType.STRING),
            billing=ddb.Billing.on_demand(),
            time_to_live_attribute="expiresAt",
            removal_policy=RemovalPolicy.DESTROY,
        )
        conn_env = {"CONNECTIONS_TABLE": self.connections.table_name}

        # ── WebSocket API ──
        authorizer_fn = functions.make(self, "WsAuthorizerFn", "ws_authorizer", environment={
            "USER_POOL_ID": auth.user_pool.user_pool_id,
            "USER_POOL_CLIENT_ID": auth.user_pool_client.user_pool_client_id,
        })
        ws_fn = functions.make(self, "WsHandlerFn", "ws_handler", environment=conn_env)
        self.connections.grant_read_write_data(ws_fn)

        # 브라우저 WebSocket은 헤더를 못 붙이므로 토큰을 쿼리 문자열로 받는다. 토큰이 없으면 Lambda 호출 없이 401이다
        ws_authorizer = authorizers.WebSocketLambdaAuthorizer(
            "WsAuthorizer", authorizer_fn, identity_source=["route.request.querystring.token"],
        )
        ws_integration = integrations.WebSocketLambdaIntegration("WsIntegration", ws_fn)
        self.ws_api = apigwv2.WebSocketApi(
            self, "WsApi",
            api_name="foodtruck-order-ws",
            connect_route_options=apigwv2.WebSocketRouteOptions(integration=ws_integration, authorizer=ws_authorizer),
            disconnect_route_options=apigwv2.WebSocketRouteOptions(integration=ws_integration),
            # 클라이언트 핑({"type":"PING"})에 PONG을 돌려주려고 경로 응답을 켠다
            default_route_options=apigwv2.WebSocketRouteOptions(integration=ws_integration, return_response=True),
        )
        self.ws_stage = apigwv2.WebSocketStage(
            self, "WsStage", web_socket_api=self.ws_api, stage_name="prod", auto_deploy=True,
            # 클라이언트가 보낼 메시지는 핑뿐이다. 남용을 막을 만큼만 낮게 둔다
            throttle=apigwv2.ThrottleSettings(rate_limit=50, burst_limit=100),
        )
        # config.json의 wsUrl. wss://{apiId}.execute-api.{region}.amazonaws.com/prod
        self.ws_url: str = self.ws_stage.url

        # ── 상태 변경 알림 ──
        self.rule_dlq = sqs.Queue(self, "NotifyRuleDlq", retention_period=Duration.days(14))
        self.notify_failures = sqs.Queue(self, "NotifyFailureQueue", retention_period=Duration.days(14))
        self.notify_fn = functions.make(self, "NotifyFn", "notify",
                                        environment={**conn_env, "WS_ENDPOINT": self.ws_stage.callback_url},
                                        on_failure=destinations.SqsDestination(self.notify_failures), retry_attempts=2)
        data.notifications.grant_read_write_data(self.notify_fn)
        self.connections.grant_read_write_data(self.notify_fn)  # 끊긴 연결(410) 정리
        self.ws_stage.grant_management_api_access(self.notify_fn)  # execute-api:ManageConnections
        events.Rule(
            self, "OrderStatusChangedRule",
            event_bus=bus,
            event_pattern=events.EventPattern(source=[EVENT_SOURCE], detail_type=[DETAIL_TYPE]),
            targets=[targets.LambdaFunction(self.notify_fn, dead_letter_queue=self.rule_dlq, retry_attempts=8,
                                            max_event_age=Duration.hours(2))],
        )
