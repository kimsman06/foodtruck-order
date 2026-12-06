"""[담당: auth/api 에이전트] REST API, 엔드포인트 함수, CloudFront 전용 API 키.

지금은 기존 경로(접두사 없음, 인증 없음)를 그대로 옮겨 두었다. /api 접두사, Cognito 권한 부여자,
PLAN의 새 경로를 이 파일에서 만든다.
"""
from aws_cdk import aws_apigateway as apigw, aws_iam as iam, aws_lambda as _lambda, aws_stepfunctions as sfn, custom_resources as cr
from constructs import Construct

from .auth import Auth
from .base import Functions
from .data import Data


class Api(Construct):
    def __init__(self, scope: Construct, construct_id: str, *, data: Data, functions: Functions,
                 state_machine: sfn.IStateMachine, auth: Auth, stats_fn: _lambda.IFunction) -> None:
        super().__init__(scope, construct_id)
        fn = lambda name, module, **kw: functions.make(self, name, module, **kw)  # noqa: E731
        create_fn = fn("CreateOrderFn", "create_order", environment={"STATE_MACHINE_ARN": state_machine.state_machine_arn})
        callback_fn = fn("PaymentCallbackFn", "payment_callback")
        status_fn = fn("UpdateStatusFn", "update_status")
        get_fn = fn("GetOrderFn", "get_order")
        inventory_fn = fn("InventoryAdminFn", "inventory_admin")
        data.orders.grant_read_write_data(create_fn)
        data.inventory.grant_read_data(create_fn)
        data.idempotency.grant_read_write_data(create_fn)
        data.contacts.grant_write_data(create_fn)
        state_machine.grant_start_execution(create_fn)
        data.orders.grant_read_data(callback_fn)
        state_machine.grant_task_response(callback_fn)
        data.orders.grant_read_write_data(status_fn)
        for t in (data.orders, data.inventory, data.payments, data.notifications):
            t.grant_read_data(get_fn)
        data.contacts.grant_read_data(get_fn)
        data.inventory.grant_read_write_data(inventory_fn)
        self.functions = [create_fn, callback_fn, status_fn, get_fn, inventory_fn]

        api = apigw.RestApi(
            self, "OrderApi",
            # 계정 전체 설정(API Gateway CloudWatch 역할)을 바꾸지 않는다
            cloud_watch_role=False,
            deploy_options=apigw.StageOptions(stage_name="v1", throttling_rate_limit=50, throttling_burst_limit=100,
                                              tracing_enabled=True),
            # 모든 메서드가 API 키를 요구한다. 키는 CloudFront만 알고 있으므로 API 주소로 직접 부르면 403이 난다
            default_method_options=apigw.MethodOptions(api_key_required=True),
            default_cors_preflight_options=apigw.CorsOptions(allow_origins=apigw.Cors.ALL_ORIGINS,
                                                             allow_headers=["Content-Type", "Idempotency-Key"]),
        )
        self.rest_api = api
        orders_res = api.root.add_resource("orders")
        orders_res.add_method("POST", apigw.LambdaIntegration(create_fn))
        order_res = orders_res.add_resource("{orderId}")
        order_res.add_method("GET", apigw.LambdaIntegration(get_fn))
        order_res.add_resource("payment").add_method("POST", apigw.LambdaIntegration(callback_fn))
        order_res.add_resource("status").add_method("PATCH", apigw.LambdaIntegration(status_fn))
        menu_res = api.root.add_resource("trucks").add_resource("{truckId}").add_resource("menus").add_resource("{menuId}")
        menu_res.add_method("GET", apigw.LambdaIntegration(inventory_fn))
        menu_res.add_method("PUT", apigw.LambdaIntegration(inventory_fn))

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
