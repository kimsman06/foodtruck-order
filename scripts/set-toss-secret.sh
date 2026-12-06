#!/usr/bin/env bash
# 토스페이먼츠 결제위젯 연동 키 한 쌍을 넣는다.
#   시크릿 키(test_gsk_...)   → Secrets Manager  foodtruck/toss-secret-key
#   클라이언트 키(test_gck_...) → SSM 파라미터     /foodtruck/toss-client-key (공개용, 배포 때 config.json으로 내려감)
# 두 키 모두 화면에 보이지 않게 입력받고(read -rs), 표준 입력으로만 aws CLI에 넘긴다.
# 명령행 인자로 넘기면 ps 같은 프로세스 목록과 셸 기록에 키가 남기 때문이다.
# 클라이언트 키는 다음 `cdk deploy` 때 config.json에 반영된다.
set -euo pipefail
set +x  # 호출한 셸이 추적 모드여도 키가 찍히지 않게

PROFILE="cloud-class"
REGION="ap-northeast-2"
SECRET_ID="foodtruck/toss-secret-key"
CLIENT_PARAM="/foodtruck/toss-client-key"

SECRET_KEY=""
CLIENT_KEY=""
trap 'unset SECRET_KEY CLIENT_KEY' EXIT

read -rs -p "토스 결제위젯 클라이언트 키 (test_gck_..., 입력은 보이지 않음): " CLIENT_KEY
echo
read -rs -p "토스 결제위젯 시크릿 키 (test_gsk_..., 입력은 보이지 않음): " SECRET_KEY
echo
# 복사하며 딸려 온 공백·줄바꿈을 지운다
CLIENT_KEY="${CLIENT_KEY//[[:space:]]/}"
SECRET_KEY="${SECRET_KEY//[[:space:]]/}"

# 잘못 넣은 값도 비밀일 수 있으므로 오류 메시지에 내용은 보여주지 않는다
case "$CLIENT_KEY" in
  test_gck_?*|test_ck_?*|live_gck_?*|live_ck_?*) ;;
  *) echo "클라이언트 키 형식이 다르다. test_gck_ 로 시작해야 한다(시크릿 키 test_gsk_ 를 넣지 않았는지 확인)." >&2; exit 1 ;;
esac
case "$SECRET_KEY" in
  test_gsk_?*|test_sk_?*|live_gsk_?*|live_sk_?*) ;;
  *) echo "시크릿 키 형식이 다르다. test_gsk_ 로 시작해야 한다." >&2; exit 1 ;;
esac

# 한 쌍인지 확인한다: 결제위젯 키(gck/gsk)와 API 개별 연동 키(ck/sk), 테스트와 라이브를 섞지 않는다
client_kind="${CLIENT_KEY%%_*}_$(cut -d_ -f2 <<<"$CLIENT_KEY")"
secret_kind="${SECRET_KEY%%_*}_$(cut -d_ -f2 <<<"$SECRET_KEY")"
case "$client_kind/$secret_kind" in
  test_gck/test_gsk|live_gck/live_gsk|test_ck/test_sk|live_ck/live_sk) ;;
  *) echo "두 키가 한 쌍이 아니다($client_kind / $secret_kind). 같은 연동 방식·같은 환경의 키를 넣는다." >&2; exit 1 ;;
esac
if [[ "$client_kind" != test_gck ]]; then
  echo "주의: 결제위젯 테스트 키(test_gck_/test_gsk_)가 아니다($client_kind)." >&2
fi
if [[ "$client_kind" == live_* ]]; then
  echo "경고: 라이브 키다. 실제 카드 결제가 일어난다." >&2
  read -r -p "정말 라이브 키를 넣으려면 LIVE 를 입력: " answer
  [[ "$answer" == "LIVE" ]] || { echo "취소했다." >&2; exit 1; }
fi

# printf는 셸 내장 명령이라 키가 별도 프로세스의 인자로 드러나지 않는다
printf '%s' "$SECRET_KEY" | aws secretsmanager put-secret-value \
  --profile "$PROFILE" --region "$REGION" \
  --secret-id "$SECRET_ID" \
  --secret-string file:///dev/stdin \
  --query VersionId --output text >/dev/null
printf '%s' "$CLIENT_KEY" | aws ssm put-parameter \
  --profile "$PROFILE" --region "$REGION" \
  --name "$CLIENT_PARAM" --type String --overwrite \
  --value file:///dev/stdin \
  --query Version --output text >/dev/null
unset SECRET_KEY CLIENT_KEY

echo "저장했다: 시크릿 키 → $SECRET_ID, 클라이언트 키 → $CLIENT_PARAM"
echo "결제 Lambda는 늦어도 5분 안에 새 시크릿 키를 읽는다. config.json의 클라이언트 키는 다음 cdk deploy 때 반영된다."
