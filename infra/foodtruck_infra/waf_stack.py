"""[담당: hosting 에이전트] CloudFront용 WAF 웹 ACL.

CloudFront에 붙이는 웹 ACL(scope=CLOUDFRONT)은 us-east-1에만 만들 수 있어서 본 스택(ap-northeast-2)과 나눴다.
본 스택은 cross_region_references로 ARN을 받아 Distribution의 web_acl_id에 넣는다.

규칙(우선순위 순):
0. ApiRateLimit: /api/ 요청을 IP당 5분에 limit개(기본 1000)까지. 넘으면 차단한다.
   화면·이미지 요청은 세지 않는다. 행사장 이동통신망은 여러 사람이 같은 공인 IP(CGNAT)를 쓸 수 있어서다.
1. AWSManagedRulesCommonRuleSet: 일반 공격(XSS, 경로 조작, 과도한 크기 등). 재정의한 규칙은 없다.
   SizeRestrictions_BODY(본문 8KB)는 주문·메뉴 JSON이 1KB 안팎이라 그대로 둔다.
2. AWSManagedRulesKnownBadInputsRuleSet: Log4j 등 알려진 악성 입력.
"""
from aws_cdk import CfnOutput, Stack, aws_wafv2 as wafv2
from constructs import Construct


def _visibility(name: str) -> wafv2.CfnWebACL.VisibilityConfigProperty:
    return wafv2.CfnWebACL.VisibilityConfigProperty(
        cloud_watch_metrics_enabled=True, metric_name=name, sampled_requests_enabled=True)


def _managed(name: str, priority: int) -> wafv2.CfnWebACL.RuleProperty:
    return wafv2.CfnWebACL.RuleProperty(
        name=name, priority=priority,
        statement=wafv2.CfnWebACL.StatementProperty(
            managed_rule_group_statement=wafv2.CfnWebACL.ManagedRuleGroupStatementProperty(
                vendor_name="AWS", name=name)),
        # none = 규칙 그룹 자체의 동작(차단)을 그대로 쓴다
        override_action=wafv2.CfnWebACL.OverrideActionProperty(none={}),
        visibility_config=_visibility(name),
    )


class WafStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, *, rate_limit: int = 1000, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)
        rate_rule = wafv2.CfnWebACL.RuleProperty(
            name="ApiRateLimit", priority=0,
            statement=wafv2.CfnWebACL.StatementProperty(
                rate_based_statement=wafv2.CfnWebACL.RateBasedStatementProperty(
                    limit=rate_limit, aggregate_key_type="IP", evaluation_window_sec=300,
                    scope_down_statement=wafv2.CfnWebACL.StatementProperty(
                        byte_match_statement=wafv2.CfnWebACL.ByteMatchStatementProperty(
                            field_to_match=wafv2.CfnWebACL.FieldToMatchProperty(uri_path={}),
                            positional_constraint="STARTS_WITH",
                            search_string="/api/",
                            text_transformations=[wafv2.CfnWebACL.TextTransformationProperty(priority=0, type="NONE")],
                        )),
                )),
            action=wafv2.CfnWebACL.RuleActionProperty(block={}),
            visibility_config=_visibility("ApiRateLimit"),
        )
        self.web_acl = wafv2.CfnWebACL(
            self, "WebAcl",
            scope="CLOUDFRONT",
            default_action=wafv2.CfnWebACL.DefaultActionProperty(allow={}),
            visibility_config=_visibility("FoodtruckOrderWebAcl"),
            rules=[
                rate_rule,
                _managed("AWSManagedRulesCommonRuleSet", 1),
                _managed("AWSManagedRulesKnownBadInputsRuleSet", 2),
            ],
        )
        self.web_acl_arn = self.web_acl.attr_arn
        CfnOutput(self, "WebAclArn", value=self.web_acl_arn)
