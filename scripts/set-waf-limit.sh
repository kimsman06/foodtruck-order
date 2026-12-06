#!/usr/bin/env bash
# CloudFront WAF 속도 기반 규칙(ApiRateLimit)의 한도를 바꾼다. 부하 시연용.
#   사용: scripts/set-waf-limit.sh <한도>     예) scripts/set-waf-limit.sh 100000   (L-3 동안)
#                                                 scripts/set-waf-limit.sh 1000     (원래 값, L-5 전에)
# 한도는 IP 하나가 5분(300초) 동안 보낼 수 있는 /api/ 요청 수다. 허용 범위는 10 ~ 2,000,000,000.
# WAF 스택(us-east-1)만 다시 배포한다. 웹 ACL은 제자리에서 갱신되어 ARN이 그대로이므로 본 스택은 바뀌지 않는다.
# WAF 변경은 보통 1분 안팎에 전 세계로 퍼진다. 한도를 바꾸면 규칙 집계가 초기화되어 최대 1분쯤 차단이 멈출 수 있다.
#
# 주의: 1000이 아닌 값으로 배포해 둔 채 나중에 `cdk deploy --all`처럼 WAF 스택까지 함께 배포하면
# 한도가 기본값 1000으로 돌아간다. 시연이 끝나면 이 스크립트로 1000을 다시 넣어 둔다.
set -euo pipefail

PROFILE="cloud-class"
REGION="us-east-1"
STACK="FoodtruckOrderWaf"
RULE="ApiRateLimit"
MIN=10
MAX=2000000000

if [ $# -ne 1 ]; then
  echo "사용: $0 <한도(${MIN}~${MAX}, IP당 5분 /api/ 요청 수)>" >&2
  exit 1
fi
LIMIT="$1"
# 앞자리 0이 없는 양의 정수만 받는다(10자리까지 받고 범위는 아래에서 다시 본다)
if ! [[ "$LIMIT" =~ ^[1-9][0-9]{0,9}$ ]] || [ "$LIMIT" -lt "$MIN" ] || [ "$LIMIT" -gt "$MAX" ]; then
  echo "한도는 ${MIN} 이상 ${MAX} 이하의 정수여야 한다(받은 값: ${LIMIT})" >&2
  exit 1
fi

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

# 12자리 계정 ID가 화면·녹화에 남지 않게 가린다
mask() { sed -E 's/[0-9]{12}/************/g'; }

# 현재 웹 ACL의 속도 규칙 한도와 평가 구간을 읽는다. 스택 출력의 ARN에서 이름과 ID를 얻는다
current_limit() {
  local arn name id
  arn="$(aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" --profile "$PROFILE" \
    --query "Stacks[0].Outputs[?OutputKey=='WebAclArn'].OutputValue" --output text)"
  # arn:aws:wafv2:us-east-1:<계정>:global/webacl/<이름>/<ID>
  name="$(cut -d/ -f3 <<<"$arn")"
  id="$(cut -d/ -f4 <<<"$arn")"
  aws wafv2 get-web-acl --scope CLOUDFRONT --region "$REGION" --profile "$PROFILE" --name "$name" --id "$id" \
    --query "WebACL.Rules[?Name=='${RULE}'].Statement.RateBasedStatement.[Limit,EvaluationWindowSec]" --output text
}

if before="$(current_limit 2>&1)"; then :; else before="(읽기 실패) ${before}"; fi
echo "변경 전 ${RULE} 한도 / 평가 구간(초): $(mask <<<"$before")"
echo "WAF 스택만 배포한다: wafRateLimit=${LIMIT}"

cd "$ROOT/infra"
# --exclusively: 이 스택만 배포한다. 프로필(cloud-class)은 cdk.json이 정한다
JSII_SILENCE_WARNING_UNTESTED_NODE_VERSION=1 \
  npx cdk deploy "$STACK" --exclusively -c enableWaf=true -c wafRateLimit="$LIMIT" --require-approval never 2>&1 | mask

if after="$(current_limit 2>&1)"; then :; else after="(읽기 실패) ${after}"; fi
echo "변경 후 ${RULE} 한도 / 평가 구간(초): $(mask <<<"$after")"
echo "WAF 반영은 보통 1분 안팎이다. 차단은 CloudWatch 대시보드 FoodtruckLoadDemo의 WAF 위젯에서 본다."
