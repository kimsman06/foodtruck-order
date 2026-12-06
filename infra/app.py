#!/usr/bin/env python3
import os

import aws_cdk as cdk

from foodtruck_infra.order_saga_stack import OrderSagaStack

app = cdk.App()
OrderSagaStack(
    app, "FoodtruckOrderSaga",
    # 배포 계정은 cdk.json의 profile(cloud-class)이 정한다. 계정 ID는 공개 저장소에 쓰지 않는다
    env=cdk.Environment(account=os.environ.get("CDK_DEFAULT_ACCOUNT"), region="ap-northeast-2"),
    # 검증 시간을 줄이기 위해 결제 대기 시간을 60초로 둔다. 운영 설계값은 300초(5분)다
    payment_timeout_seconds=int(app.node.try_get_context("paymentTimeoutSeconds") or 60),
)
app.synth()
