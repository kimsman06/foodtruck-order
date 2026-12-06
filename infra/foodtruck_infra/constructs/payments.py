"""토스페이먼츠 시크릿 키(Secrets Manager)와 결제 함수 권한.

실제 키는 코드·템플릿에 넣지 않는다. 배포 때는 무작위 자리표시자만 만들고, 실제 테스트 키는 배포 뒤
scripts/set-toss-secret.sh로 넣는다. pg.py는 test_sk_/test_gsk_/live_sk_/live_gsk_로 시작하지 않는 값을
"미설정"으로 보고 실제 결제를 거절한다(모의 PG 경로는 키 없이 동작).
"""
from aws_cdk import RemovalPolicy, aws_lambda as _lambda, aws_secretsmanager as secretsmanager
from constructs import Construct

SECRET_NAME = "foodtruck/toss-secret-key"


class Payments(Construct):
    def __init__(self, scope: Construct, construct_id: str, *, payment_functions: list[_lambda.Function]) -> None:
        super().__init__(scope, construct_id)
        self.payment_functions = payment_functions

        # 주의: 스택을 지우면 이 이름은 7~30일 동안 "삭제 예정" 상태로 남아 같은 이름으로 다시 만들 수 없다.
        # 곧바로 다시 배포하려면 삭제 예정 시크릿을 강제 삭제(--force-delete-without-recovery)하거나 복구해야 한다.
        # 생성 규칙(generate_secret_string)을 바꾸면 CloudFormation이 값을 새로 만들어 넣어 둔 키를 덮으므로 건드리지 않는다.
        self.secret = secretsmanager.Secret(
            self, "TossSecretKey",
            secret_name=SECRET_NAME,
            description="토스페이먼츠 시크릿 키. 배포 뒤 scripts/set-toss-secret.sh로 테스트 키를 넣는다",
            generate_secret_string=secretsmanager.SecretStringGenerator(
                password_length=32, exclude_punctuation=True, include_space=False),
            removal_policy=RemovalPolicy.DESTROY,
        )
        for fn in payment_functions:
            self.secret.grant_read(fn)
            fn.add_environment("TOSS_SECRET_ID", self.secret.secret_arn)
