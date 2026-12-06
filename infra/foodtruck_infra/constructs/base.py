"""Lambda 함수를 같은 설정(Python 3.13, ARM64, X-Ray, 로그 1주 보관)으로 만드는 도우미."""
from pathlib import Path

from aws_cdk import Duration, RemovalPolicy, aws_lambda as _lambda, aws_logs as logs
from constructs import Construct

FUNCTIONS_DIR = str(Path(__file__).resolve().parents[3] / "backend" / "functions")


class Functions:
    """모든 함수가 backend/functions 전체를 하나의 코드 묶음으로 공유한다."""

    def __init__(self, base_env: dict):
        self.base_env = dict(base_env)
        self.code = _lambda.Code.from_asset(FUNCTIONS_DIR, exclude=["__pycache__", "*.pyc"])

    def make(self, scope: Construct, name: str, module: str, *, environment: dict | None = None,
             timeout_seconds: int = 10, memory_size: int = 256, **extra) -> _lambda.Function:
        log_group = logs.LogGroup(scope, f"{name}Logs", retention=logs.RetentionDays.ONE_WEEK,
                                  removal_policy=RemovalPolicy.DESTROY)
        return _lambda.Function(
            scope, name,
            runtime=_lambda.Runtime.PYTHON_3_13,
            architecture=_lambda.Architecture.ARM_64,
            handler=f"{module}.handler",
            code=self.code,
            environment={**self.base_env, **(environment or {})},
            timeout=Duration.seconds(timeout_seconds),
            memory_size=memory_size,
            tracing=_lambda.Tracing.ACTIVE,
            log_group=log_group,
            **extra,
        )
