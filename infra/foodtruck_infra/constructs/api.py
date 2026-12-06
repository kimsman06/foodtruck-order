"""[담당: auth/api 에이전트] REST API, 엔드포인트 함수, Cognito 권한 부여자, CloudFront 전용 API 키.

경로는 모두 /api 아래에 둔다. CloudFront /api/* → 원본 /v1/api/* 로 그대로 넘어간다.
"""
from aws_cdk import aws_apigateway as apigw, aws_iam as iam, aws_lambda as _lambda, aws_stepfunctions as sfn, custom_resources as cr
from constructs import Construct

from .auth import Auth
from .base import Functions
from .data import Data


class Api(Construct):
    def __init__(self, scope: Construct, construct_id: str, *, data: Data, functions: Functions,
                 state_machine: sfn.IStateMachine, auth: Auth, stats_fn: _lambda.IFunction,
                 live_fn: _lambda.IFunction) -> None:
        super().__init__(scope, construct_id)
        fn = lambda name, module, **kw: functions.make(self, name, module, **kw)  # noqa: E731
        create_fn = fn("CreateOrderFn", "create_order", environment={"STATE_MACHINE_ARN": state_machine.state_machine_arn})
        callback_fn = fn("PaymentCallbackFn", "payment_callback")
        status_fn = fn("UpdateStatusFn", "update_status")
        get_fn = fn("GetOrderFn", "get_order")
        inventory_fn = fn("InventoryAdminFn", "inventory_admin")
        trucks_fn = fn("ListTrucksFn", "list_trucks")
        menus_fn = fn("GetMenusFn", "get_menus")
        my_orders_fn = fn("MyOrdersFn", "my_orders")
        owner_orders_fn = fn("OwnerOrdersFn", "owner_orders")

        data.orders.grant_read_write_data(create_fn)
        data.inventory.grant_read_data(create_fn)
        data.idempotency.grant_read_write_data(create_fn)
        data.contacts.grant_write_data(create_fn)
        state_machine.grant_start_execution(create_fn)
        data.orders.grant_read_data(callback_fn)
        state_machine.grant_task_response(callback_fn)
        data.orders.grant_read_write_data(status_fn)
        for t in (data.orders, data.inventory, data.payments, data.notifications, data.contacts):
            t.grant_read_data(get_fn)
        data.inventory.grant_read_write_data(inventory_fn)
        for f in (trucks_fn, menus_fn):
            data.inventory.grant_read_data(f)
        # TableV2의 grant_read_data는 GSI(byCustomer, byTruck) ARN까지 포함한다
        for f in (my_orders_fn, owner_orders_fn):
            data.orders.grant_read_data(f)
        self.functions = [create_fn, callback_fn, status_fn, get_fn, inventory_fn, trucks_fn, menus_fn,
                          my_orders_fn, owner_orders_fn]

        # 프로비저닝된 동시성은 상시 과금이라 기본 0(만들지 않음). 행사 당일에만 -c provisionedConcurrency=N 으로 켠다
        provisioned = int(self.node.try_get_context("provisionedConcurrency") or 0)
        create_target: _lambda.IFunction = create_fn
        if provisioned > 0:
            create_target = _lambda.Alias(self, "CreateOrderLive", alias_name="live", version=create_fn.current_version,
                                          provisioned_concurrent_executions=provisioned)

        api = apigw.RestApi(
            self, "OrderApi",
            # 계정 전체 설정(API Gateway CloudWatch 역할)을 바꾸지 않는다
            cloud_watch_role=False,
            deploy_options=apigw.StageOptions(stage_name="v1", throttling_rate_limit=50, throttling_burst_limit=100,
                                              tracing_enabled=True),
            # 모든 메서드가 API 키를 요구한다. 키는 CloudFront만 알고 있으므로 API 주소로 직접 부르면 403이 난다
            default_method_options=apigw.MethodOptions(api_key_required=True),
            default_cors_preflight_options=apigw.CorsOptions(
                allow_origins=apigw.Cors.ALL_ORIGINS,
                allow_headers=["Content-Type", "Authorization", "Idempotency-Key"],
            ),
        )
        self.rest_api = api
        # 권한 부여자·API 키 거절 같은 API Gateway 자체 오류도 {"code","message"} 형식과 CORS 헤더로 돌려준다
        for response_type in (apigw.ResponseType.DEFAULT_4_XX, apigw.ResponseType.DEFAULT_5_XX):
            api.add_gateway_response(
                f"Gw{response_type.response_type}",
                type=response_type,
                response_headers={"Access-Control-Allow-Origin": "'*'"},
                templates={"application/json": '{"code":"$context.error.responseType","message":$context.error.messageString}'},
            )

        # 프론트엔드는 ID 토큰을 Authorization 헤더에 그대로 넣는다. 그룹 검사는 각 Lambda가 한다
        authorizer = apigw.CognitoUserPoolsAuthorizer(self, "CognitoAuthorizer", cognito_user_pools=[auth.user_pool],
                                                      identity_source="method.request.header.Authorization")

        def route(resource, method, function, *, public=False):
            options = {} if public else {"authorizer": authorizer, "authorization_type": apigw.AuthorizationType.COGNITO}
            resource.add_method(method, apigw.LambdaIntegration(function), **options)

        root = api.root.add_resource("api")
        trucks = root.add_resource("trucks")
        route(trucks, "GET", trucks_fn, public=True)
        menus = trucks.add_resource("{truckId}").add_resource("menus")
        route(menus, "GET", menus_fn, public=True)
        menu = menus.add_resource("{menuId}")
        route(menu, "GET", inventory_fn, public=True)  # 검증 스크립트가 메뉴 하나의 재고를 읽는다
        route(menu, "PUT", inventory_fn)

        orders = root.add_resource("orders")
        route(orders, "POST", create_target)
        order = orders.add_resource("{orderId}")
        route(order, "GET", get_fn)
        route(order.add_resource("payment"), "POST", callback_fn)
        route(order.add_resource("status"), "PATCH", status_fn)

        route(root.add_resource("me").add_resource("orders"), "GET", my_orders_fn)
        route(root.add_resource("owner").add_resource("orders"), "GET", owner_orders_fn)
        admin = root.add_resource("admin")
        route(admin.add_resource("stats"), "GET", stats_fn)
        # 운영자 실시간 현황(live 구성 요소의 DynamoDB 집계). Lambda가 admins 그룹을 다시 검사한다
        route(admin.add_resource("live"), "GET", live_fn)

        # ── API 직접 호출 차단: CloudFront만 API 키를 붙여 원본을 부른다 ─────────
        # 키 값은 API Gateway가 만들고(템플릿·코드에 값이 없다), 배포 중 커스텀 리소스가 읽어 CloudFront 원본 헤더에 넣는다.
        # Secrets Manager(비밀당 월 0.4달러) 대신 무료인 이 방식을 쓴다
        api_key = apigw.ApiKey(self, "CloudFrontOriginKey", description="CloudFront 원본 요청 전용 키")
        usage_plan = api.add_usage_plan("CloudFrontUsagePlan", throttle=apigw.ThrottleSettings(rate_limit=50, burst_limit=100),
                                        api_stages=[apigw.UsagePlanPerApiStage(api=api, stage=api.deployment_stage)])
        usage_plan.add_api_key(api_key)
        self.origin_key_value = cr.AwsCustomResource(
            self, "ReadOriginKeyValue",
            on_update=cr.AwsSdkCall(
                service="APIGateway", action="getApiKey",
                parameters={"apiKey": api_key.key_id, "includeValue": True},
                physical_resource_id=cr.PhysicalResourceId.of(api_key.key_id),
                output_paths=["value"],
                # 응답(키 값)이 커스텀 리소스 로그에 남지 않게 한다
                logging=cr.Logging.with_data_hidden(),
            ),
            policy=cr.AwsCustomResourcePolicy.from_statements([
                iam.PolicyStatement(actions=["apigateway:GET"], resources=[api_key.key_arn]),
            ]),
            install_latest_aws_sdk=False,
        ).get_response_field("value")
