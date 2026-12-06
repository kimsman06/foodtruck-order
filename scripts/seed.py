#!/usr/bin/env python3
"""시연용 데이터와 계정을 만든다: 푸드트럭 3대와 부하 시연 트럭(truck-demo), 메뉴, 고객·검증용 고객·트럭별 사업자·운영자 계정.

사용법(저장소 루트에서):
    infra/.venv/bin/python scripts/seed.py [--stack FoodtruckOrderSaga] [--reset-stock]

- AWS 자격 증명은 cloud-class 프로필만 쓴다.
- 비밀번호는 저장소 밖 ~/.config/foodtruck/demo-accounts.txt(권한 600)에만 쓰고, 화면에는 파일 경로만 출력한다.
- 여러 번 실행해도 된다. 이미 있는 계정은 파일에 적힌 비밀번호를 그대로 쓰고, 메뉴 재고는 --reset-stock일 때만 다시 채운다.
"""
import argparse
import json
import os
import secrets
import string
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

PROFILE, REGION = "cloud-class", "ap-northeast-2"
ACCOUNTS_FILE = Path.home() / ".config" / "foodtruck" / "demo-accounts.txt"

TRUCKS = [
    {"truckId": "truck-tteok", "name": "떡볶이 연구소", "location": "학생회관 앞", "waitMinutes": 10, "menus": [
        ("tteokbokki", "국물 떡볶이", 4500, 80), ("sundae", "찹쌀 순대", 4000, 60), ("twigim", "모둠 튀김", 5000, 50)]},
    {"truckId": "truck-taco", "name": "타코 스테이션", "location": "본관 잔디밭", "waitMinutes": 15, "menus": [
        ("taco", "불고기 타코", 6000, 50), ("nachos", "치즈 나초", 5000, 40), ("quesadilla", "케사디야", 7000, 30)]},
    {"truckId": "truck-hotdog", "name": "핫도그 공장", "location": "공학관 광장", "waitMinutes": 5, "menus": [
        ("hotdog", "감자 핫도그", 3500, 100), ("corndog", "모짜렐라 핫도그", 4000, 80), ("lemonade", "레몬에이드", 3000, 120)]},
    # 부하 시연(L-1~L-5) 전용 트럭. 사업자 보드에 모의 PG 주문도 보인다(owner_orders.DEMO_TRUCK_ID).
    # 분당 수백 건을 몇 분 받아도 품절되지 않게 재고를 넉넉히 둔다. L-1용 재고 10개 메뉴는 부하 스크립트가 PUT으로 맞춘다
    {"truckId": "truck-demo", "name": "축제 시연 트럭", "location": "대운동장 중앙 무대 옆", "waitMinutes": 10, "menus": [
        ("demo-bibimbap", "시연 비빔밥", 6000, 500), ("demo-dumpling", "시연 군만두", 4000, 500),
        ("demo-icetea", "시연 아이스티", 2500, 500)]},
]

# role, 이메일, 그룹, custom:truckId
ACCOUNTS = [
    ("customer", "customer@example.com", ["customers"], None),
    ("tester", "tester@example.com", ["customers", "testers"], None),
    ("admin", "admin@example.com", ["admins"], None),
] + [(f"owner:{t['truckId']}", f"owner-{t['truckId']}@example.com", ["owners"], t["truckId"]) for t in TRUCKS]


def stack_outputs(session, stack):
    cfn = session.client("cloudformation")
    outputs = cfn.describe_stacks(StackName=stack)["Stacks"][0].get("Outputs", [])
    return {o["OutputKey"]: o["OutputValue"] for o in outputs}


def seed_trucks(session, table_name, reset_stock):
    table = session.resource("dynamodb").Table(table_name)
    for t in TRUCKS:
        table.put_item(Item={"pk": "TRUCKS", "sk": f"TRUCK#{t['truckId']}", "truckId": t["truckId"], "name": t["name"],
                             "location": t["location"], "waitMinutes": t["waitMinutes"], "open": True})
        for menu_id, name, price, stock in t["menus"]:
            key = {"pk": f"TRUCK#{t['truckId']}", "sk": f"MENU#{menu_id}"}
            if reset_stock or "Item" not in table.get_item(Key=key):
                table.put_item(Item={**key, "menuId": menu_id, "name": name, "price": price, "stock": stock})
            else:
                # 가격·이름만 맞추고, 시연 중 바뀐 재고는 그대로 둔다
                table.update_item(Key=key, UpdateExpression="SET #n = :n, price = :p, menuId = :m",
                                  ExpressionAttributeNames={"#n": "name"},
                                  ExpressionAttributeValues={":n": name, ":p": price, ":m": menu_id})


def load_passwords():
    if not ACCOUNTS_FILE.exists():
        return {}
    found = {}
    for line in ACCOUNTS_FILE.read_text().splitlines():
        parts = line.split()
        if len(parts) == 3 and not line.startswith("#"):
            found[parts[1]] = parts[2]
    return found


def new_password():
    # 기본 정책(8자 이상, 대·소문자, 숫자, 기호)을 항상 만족하게 만든다
    alphabet = string.ascii_letters + string.digits
    body = "".join(secrets.choice(alphabet) for _ in range(14))
    return f"Ft{body}9!"


def seed_accounts(session, pool_id):
    idp = session.client("cognito-idp")
    known = load_passwords()
    rows = []
    for role, email, groups, truck_id in ACCOUNTS:
        password = known.get(email) or new_password()
        attrs = [{"Name": "email", "Value": email}, {"Name": "email_verified", "Value": "true"}]
        if truck_id:
            attrs.append({"Name": "custom:truckId", "Value": truck_id})
        try:
            idp.admin_create_user(UserPoolId=pool_id, Username=email, UserAttributes=attrs, MessageAction="SUPPRESS")
        except ClientError as err:
            if err.response["Error"]["Code"] != "UsernameExistsException":
                raise
            # 사업자 트럭 속성은 관리자 API로만 바꿀 수 있다(앱 클라이언트는 쓰기 불가)
            idp.admin_update_user_attributes(UserPoolId=pool_id, Username=email, UserAttributes=attrs[1:])
        idp.admin_set_user_password(UserPoolId=pool_id, Username=email, Password=password, Permanent=True)
        for g in groups:
            idp.admin_add_user_to_group(UserPoolId=pool_id, Username=email, GroupName=g)
        rows.append((role, email, password))
    return rows


def write_accounts(rows, outputs):
    ACCOUNTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(ACCOUNTS_FILE.parent, 0o700)
    lines = ["# 푸드트럭 시연 계정(role email password). 저장소에 올리지 않는다.",
             f"# CloudFront: {outputs.get('CloudFrontUrl', '')}"]
    lines += [f"{r} {e} {p}" for r, e, p in rows]
    fd = os.open(ACCOUNTS_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(lines) + "\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stack", default="FoodtruckOrderSaga")
    parser.add_argument("--reset-stock", action="store_true")
    args = parser.parse_args()

    session = boto3.Session(profile_name=PROFILE, region_name=REGION)
    outputs = stack_outputs(session, args.stack)
    seed_trucks(session, outputs["InventoryTableName"], args.reset_stock)
    rows = seed_accounts(session, outputs["UserPoolId"])
    write_accounts(rows, outputs)
    print(json.dumps({"trucks": [t["truckId"] for t in TRUCKS], "accounts": len(rows),
                      "passwordFile": str(ACCOUNTS_FILE)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
