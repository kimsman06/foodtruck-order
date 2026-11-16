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

설계 중 Saga와 이벤트 처리 흐름, 그리고 CloudFront를 통한 API 진입만 구현했다. WAF, Cognito,
WebSocket API, Firehose·Athena는 이 스택에 없다. 알림은 WebSocket 전송 대신 `Notifications` 테이블에 기록해
중복 여부를 확인한다. 키 구조는 검증 편의를 위해 설계 문서의 데이터 모델보다 단순하다.

## 보안·데이터 처리

- **API 직접 호출 차단**: 모든 API 메서드가 API 키를 요구하고, 그 키는 CloudFront가 원본 요청 헤더(`x-api-key`)로만
  붙인다. 키 값은 API Gateway가 만들고 배포 중 커스텀 리소스가 읽어 CloudFront에 넣으므로 코드·템플릿에 없다.
  API Gateway 주소로 직접 부르면 403이 난다(T-10).
- **WAF 미포함**: 웹 ACL은 월 5달러와 규칙당 월 1달러가 고정으로 나간다. 검증 스택은 짧게 띄웠다 지우고,
  비용 경보를 쓸 수 없는 계정이라 넣지 않았다. 대신 API Gateway 스테이지·사용량 계획 스로틀(초당 50, 버스트 100)로
  요청량을 제한한다. 운영 설계에서는 CloudFront에 WAF(속도 기반 규칙, AWS 관리형 규칙)를 붙인다.
- **금액은 서버가 계산**: 주문 금액은 메뉴에 저장된 `price`로 계산하고 클라이언트 가격은 받지 않는다. 결제 콜백의
  `amount`는 PG가 보고한 값일 뿐이며, 결제 단계가 주문 금액과 다르면 `AmountMismatch`로 취소한다(T-11).
  PG 호출은 `backend/functions/pg.py`의 `approve`·`cancel`에 모았다. 토스페이먼츠 테스트 키로 바꿀 때 이 파일만 고친다.
- **멱등 키**: 키를 CLAIMED로 선점한 뒤 주문 저장 → Saga 시작 → STARTED 순서로 진행한다. 중간에 실패해도 같은 키로
  다시 요청하면 이어서 처리하고, 응답은 주문이 저장된 뒤에만 나간다. 같은 키로 다른 내용을 보내면 422.
- **개인정보**: 주문의 `phone`(선택)은 스트림이 없는 `Contacts` 테이블에만 저장한다. 주문 테이블에 두면 Streams → 이벤트 버스
  (→ 통계 S3)로 전화번호가 흘러가기 때문이다. 쓰기는 create_order, 읽기는 get_order만 할 수 있고, 로그와 조회 응답에는
  마스킹된 값만 나간다. Saga 입력에도 넣지 않는다.
- **보존 기간**: Orders·Payments·Notifications·Contacts는 `expiresAt`(기본 30일) TTL로 지워진다. 멱등 키는 24시간.

## 배포와 검증

```bash
cd infra
python3.14 -m venv .venv && .venv/bin/pip install -r requirements.txt
npm install
npx cdk bootstrap        # 계정·리전당 처음 한 번
npx cdk deploy           # cdk.json의 profile(cloud-class)로 배포
python3 ../tests/run_scenarios.py <CloudFrontUrl> --direct <ApiUrl>
npx cdk destroy          # 검증이 끝나면 바로 삭제
```

CloudFront 배포 생성·삭제에 각각 몇 분이 걸린다. 메뉴 조회(`GET /trucks/...`)는 CloudFront가 5초 캐시하며,
검증 스크립트는 쿼리 문자열 `v`를 바꿔 원본 재고를 읽는다.

결제 대기 시간은 검증을 위해 60초로 두었다. 설계값(300초)으로 바꾸려면
`npx cdk deploy -c paymentTimeoutSeconds=300`.

## API 요약

| 메서드·경로 | 본문 |
|-------------|------|
| `PUT /trucks/{truckId}/menus/{menuId}` | `{"stock": 10, "price": 4500, "name": "떡볶이"}` |
| `POST /orders` (헤더 `Idempotency-Key`) | `{"truckId": "...", "items": [{"menuId": "...", "qty": 1}], "phone": "010-1234-5678"}` |
| `POST /orders/{orderId}/payment` | `{"result": "success", "amount": 4500, "paymentKey": "..."}` 또는 `{"result": "fail"}` |

## 장애 주입 플래그

주문 요청 본문의 `testFlags`로 실패 상황을 만든다.

| 플래그 | 효과 |
|--------|------|
| `pgApprove: "fail"` | 모의 PG 승인 거절 |
| `confirm: "fail"` | 주문 확정 단계 실패 |
| `refund: "fail"` | 환불 실패(재시도 후 수동 처리 대기열) |
| `notify: "fail"` | 알림 Lambda 오류 |
| `failAfterReserveOnce: true` | 재고 차감 직후 시간 초과를 한 번 흉내 |
