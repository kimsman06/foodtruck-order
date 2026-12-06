#!/usr/bin/env python3
import os

import aws_cdk as cdk

from foodtruck_infra.order_saga_stack import OrderSagaStack
from foodtruck_infra.waf_stack import WafStack

app = cdk.App()
# 배포 계정은 cdk.json의 profile(cloud-class)이 정한다. 계정 ID는 공개 저장소에 쓰지 않는다
account = os.environ.get("CDK_DEFAULT_ACCOUNT")


def _flag(name: str, default: bool) -> bool:
    # -c enableWaf=true 처럼 문자열로 들어오므로 문자열도 해석한다
    value = app.node.try_get_context(name)
    if value is None:
        return default
    return str(value).strip().lower() not in ("false", "0", "no", "off")


web_acl_arn = None
# WAF(웹 ACL 월 약 5달러 + 규칙당 1달러)는 부하 시연(L-5)으로 검증한 뒤 비용 때문에 기본으로 끈다.
# 다시 켜려면 -c enableWaf=true 로 배포한다(us-east-1에 FoodtruckOrderWaf 스택이 생기고 CloudFront에 붙는다)
if _flag("enableWaf", False):
    # CloudFront용 웹 ACL은 us-east-1에만 만들 수 있다
    waf = WafStack(
        app, "FoodtruckOrderWaf",
        env=cdk.Environment(account=account, region="us-east-1"),
        cross_region_references=True,
        rate_limit=int(app.node.try_get_context("wafRateLimit") or 1000),
    )
    cdk.Tags.of(waf).add("Project", "foodtruck-order")
    web_acl_arn = waf.web_acl_arn

OrderSagaStack(
    app, "FoodtruckOrderSaga",
    env=cdk.Environment(account=account, region="ap-northeast-2"),
    # us-east-1의 웹 ACL ARN을 받기 위해 켠다(SSM 파라미터와 커스텀 리소스로 리전 간 값을 넘긴다)
    cross_region_references=True,
    # 결제 대기 기본 시간(초). 휴대폰 카드앱 인증까지 고려해 10분이다. 검증 스크립트는 주문별로 줄인다
    payment_timeout_seconds=int(app.node.try_get_context("paymentTimeoutSeconds") or 600),
    web_acl_arn=web_acl_arn,
)
app.synth()
