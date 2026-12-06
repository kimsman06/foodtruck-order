"""Cognito 가입 확인 후 트리거: 스스로 가입한 사용자를 customers 그룹에 넣는다.

사업자·운영자·검증용 그룹은 관리 스크립트만 넣는다. 비밀번호 재설정 확인(PostConfirmation_ConfirmForgotPassword)에는 하지 않는다.
"""
import boto3

idp = boto3.client("cognito-idp")


def handler(event, _ctx):
    if event.get("triggerSource") == "PostConfirmation_ConfirmSignUp":
        # 이미 그룹에 있으면 아무 일도 일어나지 않아 재시도에 안전하다
        idp.admin_add_user_to_group(UserPoolId=event["userPoolId"], Username=event["userName"], GroupName="customers")
    return event
