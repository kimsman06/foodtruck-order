"""[담당: payments 에이전트] 토스페이먼츠 시크릿 키(Secrets Manager)와 결제 함수 권한. 지금은 비어 있다."""
from aws_cdk import aws_lambda as _lambda
from constructs import Construct


class Payments(Construct):
    def __init__(self, scope: Construct, construct_id: str, *, payment_functions: list[_lambda.Function]) -> None:
        super().__init__(scope, construct_id)
        self.payment_functions = payment_functions
