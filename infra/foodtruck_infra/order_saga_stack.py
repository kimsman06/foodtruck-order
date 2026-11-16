"""주문 Saga(Step Functions 오케스트레이션)와 주문 이후 이벤트 처리(EventBridge 코레오그래피) 검증 스택."""
import json
from pathlib import Path

from aws_cdk import (
    CfnOutput,
    Duration,
    RemovalPolicy,
    Stack,
    Tags,
    aws_apigateway as apigw,
    aws_cloudfront as cloudfront,
    aws_cloudfront_origins as origins,
    aws_dynamodb as ddb,
    aws_events as events,
    aws_events_targets as targets,
    aws_iam as iam,
    aws_lambda as _lambda,
    aws_lambda_destinations as destinations,
    aws_logs as logs,
    aws_pipes as pipes,
    aws_sqs as sqs,
    aws_stepfunctions as sfn,
    aws_stepfunctions_tasks as tasks,
    custom_resources as cr,
)
from constructs import Construct

FUNCTIONS_DIR = str(Path(__file__).resolve().parents[2] / "backend" / "functions")


class OrderSagaStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, *, payment_timeout_seconds: int, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)
        Tags.of(self).add("project", "foodtruck-order")

        # ── 데이터 ──────────────────────────────────────────────
        def table(name, sort_key=False, **extra):
            return ddb.TableV2(
                self, name,
                partition_key=ddb.Attribute(name="pk", type=ddb.AttributeType.STRING),
                sort_key=ddb.Attribute(name="sk", type=ddb.AttributeType.STRING) if sort_key else None,
                billing=ddb.Billing.on_demand(),
                removal_policy=RemovalPolicy.DESTROY,
                **extra,
            )

        # 주문·결제·알림은 expiresAt(기본 30일)이 지나면 TTL로 지운다. TTL 삭제는 Streams에 REMOVE로 오지만
        # 파이프 필터가 NewImage.status가 있는 변경만 통과시키므로 알림이 생기지 않는다
        orders = table("Orders", dynamo_stream=ddb.StreamViewType.NEW_AND_OLD_IMAGES, time_to_live_attribute="expiresAt")
        inventory = table("Inventory", sort_key=True)
        payments = table("Payments", time_to_live_attribute="expiresAt")
        idempotency = table("Idempotency", time_to_live_attribute="ttl")
        notifications = table("Notifications", sort_key=True, time_to_live_attribute="expiresAt")
        # 전화번호 전용. 스트림을 켜지 않아 이벤트 버스로 개인정보가 나가지 않는다
        contacts = table("Contacts", time_to_live_attribute="expiresAt")

        env = {
            "ORDERS_TABLE": orders.table_name,
            "INVENTORY_TABLE": inventory.table_name,
            "PAYMENTS_TABLE": payments.table_name,
            "IDEMPOTENCY_TABLE": idempotency.table_name,
            "NOTIFICATIONS_TABLE": notifications.table_name,
            "CONTACTS_TABLE": contacts.table_name,
            "RETENTION_DAYS": "30",
        }
        code = _lambda.Code.from_asset(FUNCTIONS_DIR, exclude=["__pycache__", "*.pyc"])

        def fn(name, module, **extra):
            log_group = logs.LogGroup(self, f"{name}Logs", retention=logs.RetentionDays.ONE_WEEK,
                                      removal_policy=RemovalPolicy.DESTROY)
            return _lambda.Function(
                self, name,
                runtime=_lambda.Runtime.PYTHON_3_13,
                architecture=_lambda.Architecture.ARM_64,
                handler=f"{module}.handler",
                code=code,
                environment=extra.pop("environment", env),
                timeout=Duration.seconds(10),
                memory_size=256,
                tracing=_lambda.Tracing.ACTIVE,
                log_group=log_group,
                **extra,
            )

        # ── Saga 단계 함수 ───────────────────────────────────────
        reserve_fn = fn("ReserveInventoryFn", "reserve_inventory")
        release_fn = fn("ReleaseInventoryFn", "release_inventory")
        wait_fn = fn("WaitForPaymentFn", "wait_for_payment")
        pay_fn = fn("ProcessPaymentFn", "process_payment")
        refund_fn = fn("RefundPaymentFn", "refund_payment")
        confirm_fn = fn("ConfirmOrderFn", "confirm_order")
        cancel_fn = fn("CancelOrderFn", "cancel_order")
        for f in (reserve_fn, release_fn):
            inventory.grant_read_write_data(f)
        for f in (wait_fn, confirm_fn, cancel_fn):
            orders.grant_read_write_data(f)
        for f in (pay_fn, refund_fn):
            payments.grant_read_write_data(f)

        manual_refund_queue = sqs.Queue(self, "ManualRefundQueue", retention_period=Duration.days(14))

        def invoke(name, function, **extra):
            return tasks.LambdaInvoke(self, name, lambda_function=function, payload_response_only=True,
                                      retry_on_service_exceptions=True, **extra)

        reserve = invoke("ReserveInventory", reserve_fn)
        reserve.add_retry(errors=["TransactionConflict"], max_attempts=5, interval=Duration.seconds(1),
                          backoff_rate=2, jitter_strategy=sfn.JitterType.FULL)
        reserve.add_retry(errors=["SimulatedTimeout"], max_attempts=2, interval=Duration.seconds(1))

        wait_payment = tasks.LambdaInvoke(
            self, "WaitForPayment",
            lambda_function=wait_fn,
            integration_pattern=sfn.IntegrationPattern.WAIT_FOR_TASK_TOKEN,
            payload=sfn.TaskInput.from_object({
                "orderId": sfn.JsonPath.string_at("$.orderId"),
                "taskToken": sfn.JsonPath.task_token,
            }),
            result_path="$.payment",
            task_timeout=sfn.Timeout.duration(Duration.seconds(payment_timeout_seconds)),
        )
        process_payment = invoke("ProcessPayment", pay_fn)
        confirm = invoke("ConfirmOrder", confirm_fn)

        refund = invoke("RefundPayment", refund_fn)
        refund.add_retry(errors=["RefundFailed"], max_attempts=3, interval=Duration.seconds(2), backoff_rate=2)
        to_manual_queue = tasks.SqsSendMessage(
            self, "SendToManualRefundQueue",
            queue=manual_refund_queue,
            message_body=sfn.TaskInput.from_object({
                "orderId": sfn.JsonPath.string_at("$.orderId"),
                "reason": "RefundFailed",
            }),
            result_path=sfn.JsonPath.DISCARD,
        )
        release = invoke("ReleaseInventory", release_fn)
        cancel = invoke("CancelOrder", cancel_fn)
        failed = sfn.Fail(self, "OrderCancelled", error="OrderCancelled", cause="보상 트랜잭션 실행 후 주문 취소")

        # 보상 경로: 환불 → 재고 복구 → 주문 취소 (각 단계는 할 일이 없으면 그냥 지나간다)
        cancel.next(failed)
        release.next(cancel)
        refund.next(release)
        to_manual_queue.next(release)
        refund.add_catch(to_manual_queue, errors=["States.ALL"], result_path="$.refundError")

        reserve.add_catch(cancel, errors=["OutOfStock"], result_path="$.error")
        reserve.add_catch(release, errors=["States.ALL"], result_path="$.error")
        wait_payment.add_catch(release, errors=["States.ALL"], result_path="$.error")
        process_payment.add_catch(refund, errors=["States.ALL"], result_path="$.error")
        confirm.add_catch(refund, errors=["States.ALL"], result_path="$.error")

        definition = (reserve.next(wait_payment).next(process_payment).next(confirm)
                      .next(sfn.Succeed(self, "OrderConfirmed")))
        state_machine = sfn.StateMachine(
            self, "OrderSaga",
            definition_body=sfn.DefinitionBody.from_chainable(definition),
            state_machine_type=sfn.StateMachineType.STANDARD,
            timeout=Duration.minutes(30),
            tracing_enabled=True,
        )

        # ── 주문 이후 처리: Streams → Pipes → 이벤트 버스 → 규칙 ─────────
        bus = events.EventBus(self, "OrderEventBus")
        pipe_role = iam.Role(self, "OrdersPipeRole", assumed_by=iam.ServicePrincipal("pipes.amazonaws.com"))
        orders.grant_stream_read(pipe_role)
        bus.grant_put_events_to(pipe_role)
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
            target=bus.event_bus_arn,
            target_parameters=pipes.CfnPipe.PipeTargetParametersProperty(
                event_bridge_event_bus_parameters=pipes.CfnPipe.PipeTargetEventBridgeEventBusParametersProperty(
                    detail_type="OrderStatusChanged", source="foodtruck.orders",
                ),
            ),
        )

        rule_dlq = sqs.Queue(self, "NotifyRuleDlq", retention_period=Duration.days(14))
        notify_failures = sqs.Queue(self, "NotifyFailureQueue", retention_period=Duration.days(14))
        notify_fn = fn("NotifyFn", "notify", on_failure=destinations.SqsDestination(notify_failures), retry_attempts=2)
        notifications.grant_read_write_data(notify_fn)
        events.Rule(
            self, "OrderStatusChangedRule",
            event_bus=bus,
            event_pattern=events.EventPattern(source=["foodtruck.orders"], detail_type=["OrderStatusChanged"]),
            targets=[targets.LambdaFunction(notify_fn, dead_letter_queue=rule_dlq, retry_attempts=8,
                                            max_event_age=Duration.hours(2))],
        )

        # ── API ────────────────────────────────────────────────
        create_fn = fn("CreateOrderFn", "create_order", environment={**env, "STATE_MACHINE_ARN": state_machine.state_machine_arn})
        callback_fn = fn("PaymentCallbackFn", "payment_callback")
        status_fn = fn("UpdateStatusFn", "update_status")
        get_fn = fn("GetOrderFn", "get_order")
        inventory_fn = fn("InventoryAdminFn", "inventory_admin")
        orders.grant_read_write_data(create_fn)
        inventory.grant_read_data(create_fn)
        idempotency.grant_read_write_data(create_fn)
        contacts.grant_write_data(create_fn)
        state_machine.grant_start_execution(create_fn)
        orders.grant_read_data(callback_fn)
        state_machine.grant_task_response(callback_fn)
        orders.grant_read_write_data(status_fn)
        for t in (orders, inventory, payments, notifications):
            t.grant_read_data(get_fn)
        contacts.grant_read_data(get_fn)
        inventory.grant_read_write_data(inventory_fn)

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
        key_value = cr.AwsCustomResource(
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

        api_origin = origins.RestApiOrigin(api, custom_headers={"x-api-key": key_value})
        # 메뉴 조회는 짧게 캐시한다. 쿼리 문자열 v를 캐시 키에 넣어, 검증 스크립트는 v를 바꿔 원본 재고를 읽는다
        menu_cache = cloudfront.CachePolicy(
            self, "MenuCachePolicy",
            default_ttl=Duration.seconds(5), min_ttl=Duration.seconds(0), max_ttl=Duration.seconds(10),
            query_string_behavior=cloudfront.CacheQueryStringBehavior.allow_list("v"),
        )
        distribution = cloudfront.Distribution(
            self, "OrderCdn",
            comment="foodtruck-order API",
            price_class=cloudfront.PriceClass.PRICE_CLASS_200,  # 한국 엣지를 포함하는 가장 싼 등급
            default_behavior=cloudfront.BehaviorOptions(
                origin=api_origin,
                viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.HTTPS_ONLY,
                allowed_methods=cloudfront.AllowedMethods.ALLOW_ALL,
                cache_policy=cloudfront.CachePolicy.CACHING_DISABLED,
                origin_request_policy=cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
            ),
            additional_behaviors={
                "/trucks/*": cloudfront.BehaviorOptions(
                    origin=api_origin,
                    viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.HTTPS_ONLY,
                    allowed_methods=cloudfront.AllowedMethods.ALLOW_ALL,  # 메뉴 설정(PUT)도 이 경로로 간다
                    cached_methods=cloudfront.CachedMethods.CACHE_GET_HEAD,
                    cache_policy=menu_cache,
                    origin_request_policy=cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
                ),
            },
        )

        CfnOutput(self, "CloudFrontUrl", value=f"https://{distribution.distribution_domain_name}")
        CfnOutput(self, "ApiUrl", value=api.url, description="직접 호출 차단(403) 확인용. 클라이언트는 CloudFrontUrl을 쓴다")
        CfnOutput(self, "StateMachineArn", value=state_machine.state_machine_arn)
        CfnOutput(self, "ManualRefundQueueUrl", value=manual_refund_queue.queue_url)
        CfnOutput(self, "NotifyFailureQueueUrl", value=notify_failures.queue_url)
        CfnOutput(self, "NotifyRuleDlqUrl", value=rule_dlq.queue_url)
