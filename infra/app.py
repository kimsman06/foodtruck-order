#!/usr/bin/env python3
import aws_cdk as cdk

from foodtruck_infra.order_saga_stack import OrderSagaStack

app = cdk.App()
OrderSagaStack(
    app, "FoodtruckOrderSaga",
    # 실습 계정(cloud-class 프로필)의 서울 리전에만 배포되도록 고정한다
    env=cdk.Environment(account=None, region="ap-northeast-2"),
    # 검증 시간을 줄이기 위해 결제 대기 시간을 60초로 둔다. 운영 설계값은 300초(5분)다
    payment_timeout_seconds=int(app.node.try_get_context("paymentTimeoutSeconds") or 60),
)
app.synth()
