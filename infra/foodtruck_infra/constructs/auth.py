"""[담당: auth/api 에이전트] Cognito 사용자 풀. 지금은 최소 골격이다."""
from aws_cdk import RemovalPolicy, aws_cognito as cognito
from constructs import Construct


class Auth(Construct):
    def __init__(self, scope: Construct, construct_id: str) -> None:
        super().__init__(scope, construct_id)
        self.user_pool = cognito.UserPool(
            self, "UserPool",
            self_sign_up_enabled=True,
            sign_in_aliases=cognito.SignInAliases(email=True),
            removal_policy=RemovalPolicy.DESTROY,
        )
        self.user_pool_client = self.user_pool.add_client(
            "WebClient", auth_flows=cognito.AuthFlow(user_password=True, user_srp=True),
        )
