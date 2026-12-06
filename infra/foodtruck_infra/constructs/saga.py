"""주문 Saga(Step Functions Standard): 재고 예약 → 결제 대기(작업 토큰) → 결제 승인 → 주문 확정, 실패 시 보상."""
from aws_cdk import Duration, aws_sqs as sqs, aws_stepfunctions as sfn, aws_stepfunctions_tasks as tasks
from constructs import Construct

from .base import Functions
from .data import Data


class OrderSaga(Construct):
    def __init__(self, scope: Construct, construct_id: str, *, data: Data, functions: Functions,
                 payment_timeout_seconds: int) -> None:
        super().__init__(scope, construct_id)
        fn = lambda name, module: functions.make(self, name, module)  # noqa: E731
        reserve_fn = fn("ReserveInventoryFn", "reserve_inventory")
        release_fn = fn("ReleaseInventoryFn", "release_inventory")
        wait_fn = fn("WaitForPaymentFn", "wait_for_payment")
        # 결제 승인·환불 함수는 PG(토스페이먼츠) 호출 시간을 고려해 넉넉히 둔다
        self.pay_fn = functions.make(self, "ProcessPaymentFn", "process_payment", timeout_seconds=30)
        self.refund_fn = functions.make(self, "RefundPaymentFn", "refund_payment", timeout_seconds=30)
        confirm_fn = fn("ConfirmOrderFn", "confirm_order")
        cancel_fn = fn("CancelOrderFn", "cancel_order")
        for f in (reserve_fn, release_fn, confirm_fn):
            data.inventory.grant_read_write_data(f)  # 확정 단계는 픽업 번호 카운터를 쓴다
        for f in (wait_fn, confirm_fn, cancel_fn):
            data.orders.grant_read_write_data(f)
        for f in (self.pay_fn, self.refund_fn):
            data.payments.grant_read_write_data(f)
            data.orders.grant_read_data(f)

        self.manual_refund_queue = sqs.Queue(self, "ManualRefundQueue", retention_period=Duration.days(14))

        def invoke(name, function, **extra):
            return tasks.LambdaInvoke(self, name, lambda_function=function, payload_response_only=True,
                                      retry_on_service_exceptions=True, **extra)

        reserve = invoke("ReserveInventory", reserve_fn)
        reserve.add_retry(errors=["TransactionConflict"], max_attempts=6, interval=Duration.seconds(1),
                          backoff_rate=2, jitter_strategy=sfn.JitterType.FULL)
        reserve.add_retry(errors=["SimulatedTimeout"], max_attempts=2, interval=Duration.seconds(1))

        wait_payment = tasks.LambdaInvoke(
            self, "WaitForPayment",
            lambda_function=wait_fn,
            integration_pattern=sfn.IntegrationPattern.WAIT_FOR_TASK_TOKEN,
            payload=sfn.TaskInput.from_object({
                "orderId": sfn.JsonPath.string_at("$.orderId"),
                "taskToken": sfn.JsonPath.task_token,
                "timeoutSeconds": sfn.JsonPath.number_at("$.paymentTimeoutSeconds"),
            }),
            result_path="$.payment",
            # 결제 대기 시간은 주문마다 Saga 입력으로 정한다(기본 600초, 검증 스크립트는 60초). create_order가 넣는다
            task_timeout=sfn.Timeout.at("$.paymentTimeoutSeconds"),
        )
        process_payment = invoke("ProcessPayment", self.pay_fn)
        # PG 서버 오류·시간 초과는 잠시 뒤 다시 시도한다. 승인 요청에 멱등 키를 붙여 두 번 승인되지 않는다
        process_payment.add_retry(errors=["PgUnavailable"], max_attempts=3, interval=Duration.seconds(2), backoff_rate=2)
        confirm = invoke("ConfirmOrder", confirm_fn)

        refund = invoke("RefundPayment", self.refund_fn)
        refund.add_retry(errors=["RefundFailed", "PgUnavailable"], max_attempts=3, interval=Duration.seconds(2),
                         backoff_rate=2)
        to_manual_queue = tasks.SqsSendMessage(
            self, "SendToManualRefundQueue",
            queue=self.manual_refund_queue,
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
        self.state_machine = sfn.StateMachine(
            self, "OrderSaga",
            definition_body=sfn.DefinitionBody.from_chainable(definition),
            state_machine_type=sfn.StateMachineType.STANDARD,
            timeout=Duration.minutes(30),
            tracing_enabled=True,
        )
