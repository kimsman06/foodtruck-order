#!/usr/bin/env bash
# 토스페이먼츠 시크릿 키를 Secrets Manager(foodtruck/toss-secret-key)에 넣는다.
# 키는 화면에 보이지 않게 입력받고(read -rs), 표준 입력으로만 aws CLI에 넘긴다.
# 명령행 인자로 넘기면 ps 같은 프로세스 목록과 셸 기록에 키가 남기 때문이다.
set -euo pipefail
set +x  # 호출한 셸이 추적 모드여도 키가 찍히지 않게

PROFILE="cloud-class"
REGION="ap-northeast-2"
SECRET_ID="foodtruck/toss-secret-key"

TOSS_KEY=""
trap 'unset TOSS_KEY' EXIT

read -rs -p "토스 시크릿 키 (test_sk_... 또는 test_gsk_..., 입력은 보이지 않음): " TOSS_KEY
echo
# 복사하며 딸려 온 공백·줄바꿈을 지운다
TOSS_KEY="${TOSS_KEY//[[:space:]]/}"

case "$TOSS_KEY" in
  test_sk_?*|test_gsk_?*)
    ;;
  live_sk_?*|live_gsk_?*)
    echo "경고: 라이브 키다. 실제 카드 결제가 일어난다." >&2
    read -r -p "정말 라이브 키를 넣으려면 LIVE 를 입력: " answer
    if [[ "$answer" != "LIVE" ]]; then
      echo "취소했다." >&2
      exit 1
    fi
    ;;
  "")
    echo "키가 비어 있다." >&2
    exit 1
    ;;
  *)
    # 잘못 넣은 값도 비밀일 수 있으므로 내용은 보여주지 않는다
    echo "형식이 다르다. 시크릿 키는 test_sk_ 또는 test_gsk_ 로 시작한다(클라이언트 키 test_ck_/test_gck_ 가 아님)." >&2
    exit 1
    ;;
esac

# printf는 셸 내장 명령이라 키가 별도 프로세스의 인자로 드러나지 않는다
printf '%s' "$TOSS_KEY" | aws secretsmanager put-secret-value \
  --profile "$PROFILE" --region "$REGION" \
  --secret-id "$SECRET_ID" \
  --secret-string file:///dev/stdin \
  --query VersionId --output text >/dev/null
unset TOSS_KEY

echo "저장했다($SECRET_ID). 실행 중인 결제 Lambda는 늦어도 5분 안에 새 키를 읽는다."
