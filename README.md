# 푸드트럭 주문·실시간 픽업 플랫폼

대학 축제 푸드트럭 주문 플랫폼(클라우드서비스설계 프로젝트 시나리오 02)의 구현 저장소다.
주문·결제는 AWS Step Functions 기반 Saga로 오케스트레이션하고, 주문 이후 처리는
DynamoDB Streams → EventBridge Pipes → EventBridge 이벤트 버스로 연결한다.

## 구조

| 경로 | 내용 |
|------|------|
| `infra/` | AWS CDK(Python) 앱. `FoodtruckOrderSaga` 스택 |
| `backend/functions/` | Lambda 함수 코드(Python 3.13) |
| `tests/run_scenarios.py` | 배포된 API로 검증 시나리오 T-1 ~ T-9 실행 |
| `frontend/` | 모바일 웹(예정) |

## 검증 스택 범위

설계 중 Saga와 이벤트 처리 흐름만 구현했다. CloudFront, WAF, Cognito, WebSocket API,
Firehose·Athena는 이 스택에 없다. 알림은 WebSocket 전송 대신 `Notifications` 테이블에 기록해
중복 여부를 확인한다. 키 구조는 검증 편의를 위해 설계 문서의 데이터 모델보다 단순하다.

## 배포와 검증

```bash
cd infra
python3.14 -m venv .venv && .venv/bin/pip install -r requirements.txt
npm install
npx cdk bootstrap        # 계정·리전당 처음 한 번
npx cdk deploy           # cdk.json의 profile(cloud-class)로 배포
python3 ../tests/run_scenarios.py <ApiUrl>
npx cdk destroy          # 검증이 끝나면 바로 삭제
```

결제 대기 시간은 검증을 위해 60초로 두었다. 설계값(300초)으로 바꾸려면
`npx cdk deploy -c paymentTimeoutSeconds=300`.

## 장애 주입 플래그

주문 요청 본문의 `testFlags`로 실패 상황을 만든다.

| 플래그 | 효과 |
|--------|------|
| `pgApprove: "fail"` | 모의 PG 승인 거절 |
| `confirm: "fail"` | 주문 확정 단계 실패 |
| `refund: "fail"` | 환불 실패(재시도 후 수동 처리 대기열) |
| `notify: "fail"` | 알림 Lambda 오류 |
| `failAfterReserveOnce: true` | 재고 차감 직후 시간 초과를 한 번 흉내 |
