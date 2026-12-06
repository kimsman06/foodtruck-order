"""[담당: auth/api 에이전트] Cognito 사용자 풀, 앱 클라이언트, 그룹, 가입 확인 트리거."""
from aws_cdk import RemovalPolicy, Stack, aws_cognito as cognito, aws_iam as iam
from constructs import Construct

from .base import Functions

# 권한 판단은 Lambda가 ID 토큰의 cognito:groups로 한다(common.caller). 숫자가 작을수록 우선한다
GROUPS = {"admins": 0, "owners": 1, "testers": 2, "customers": 3}


class Auth(Construct):
    def __init__(self, scope: Construct, construct_id: str, *, functions: Functions) -> None:
        super().__init__(scope, construct_id)
        stack = Stack.of(self)
        # 설계의 휴대전화 인증 대신 이메일 인증 코드를 쓴다(SMS 비용·한도). 발신은 Cognito 기본 메일(하루 50건)
        self.user_pool = cognito.UserPool(
            self, "UserPool",
            self_sign_up_enabled=True,
            sign_in_aliases=cognito.SignInAliases(email=True),
            auto_verify=cognito.AutoVerifiedAttrs(email=True),
            user_verification=cognito.UserVerificationConfig(
                email_style=cognito.VerificationEmailStyle.CODE,
                email_subject="[푸드트럭 주문] 이메일 인증 코드",
                email_body="인증 코드는 {####} 입니다.",
            ),
            standard_attributes=cognito.StandardAttributes(email=cognito.StandardAttribute(required=True, mutable=True)),
            # 사업자 계정의 트럭. 관리 스크립트(AdminUpdateUserAttributes)만 넣는다
            custom_attributes={"truckId": cognito.StringAttribute(min_len=1, max_len=64, mutable=True)},
            password_policy=cognito.PasswordPolicy(min_length=8, require_lowercase=True, require_digits=True,
                                                   require_uppercase=False, require_symbols=False),
            account_recovery=cognito.AccountRecovery.EMAIL_ONLY,
            removal_policy=RemovalPolicy.DESTROY,
        )
        self.user_pool_client = self.user_pool.add_client(
            "WebClient",
            # 브라우저 SPA와 검증 스크립트(InitiateAuth USER_PASSWORD_AUTH)가 쓰므로 비밀 값을 두지 않는다
            generate_secret=False,
            auth_flows=cognito.AuthFlow(user_password=True, user_srp=True),
            prevent_user_existence_errors=True,
            read_attributes=cognito.ClientAttributes()
            .with_standard_attributes(email=True, email_verified=True)
            .with_custom_attributes("truckId"),
            # 고객이 자기 custom:truckId를 바꿔 남의 트럭 사업자가 되지 못하게, 앱 클라이언트는 이메일만 쓸 수 있다
            write_attributes=cognito.ClientAttributes().with_standard_attributes(email=True),
        )
        self.groups = {
            name: cognito.CfnUserPoolGroup(self, f"{name.capitalize()}Group", user_pool_id=self.user_pool.user_pool_id,
                                           group_name=name, precedence=precedence)
            for name, precedence in GROUPS.items()
        }

        self.post_confirm_fn = functions.make(self, "PostConfirmFn", "cognito_post_confirm")
        # 풀 ARN으로 권한을 주면 풀 → 트리거 함수 → 역할 정책 → 풀 순환 참조가 생긴다. 이 계정·리전의 풀로 범위를 둔다
        self.post_confirm_fn.add_to_role_policy(iam.PolicyStatement(
            actions=["cognito-idp:AdminAddUserToGroup"],
            resources=[f"arn:{stack.partition}:cognito-idp:{stack.region}:{stack.account}:userpool/*"],
        ))
        self.user_pool.add_trigger(cognito.UserPoolOperation.POST_CONFIRMATION, self.post_confirm_fn)
