# 구현 계획과 세션 간 계약

최종 설계(설계 제안서 전체본 4장)를 실제로 구현하고 배포해 검증한다. 마감은 2026-12-13(일) 23:59이며, 구현은 **12/10까지** 마치고 12/11부터는 보고서 반영에 쓴다.

## 세션 분담

| 세션 | 작업 위치 | 맡는 경로 |
|------|-----------|-----------|
| cloud-orch | 과제 폴더 | 계획, 통합, GitHub 공개, 진행 관리 |
| cloud-impl (클라우드, 인프라, 백엔드) | `~/project/2026/foodtruck-order` (`main`) | `infra/`, `backend/`, `tests/`, `scripts/`, `README.md` |
| cloud-front (프론트엔드) | `~/project/2026/foodtruck-order-front` (worktree, `feat/frontend`) | `frontend/` 만 |
| cloud-report | 과제 폴더 | 최종 보고서 |

- 서로의 경로를 고치지 않는다. 계약을 바꿔야 하면 이 문서를 고치는 쪽이 상대 세션에 알린다.
- 프론트엔드 브랜치는 cloud-orch가 `main`에 병합한다.
- 보고와 질문은 `herdr agent prompt cloud-orch "..."`로 보낸다(SendMessage는 herdr 세션 사이에서 전달되지 않는다). 단계 완료나 막힌 일이 있을 때만, 3줄 이내로. 세션끼리 직접 묻는 것도 같은 방법(`cloud-impl`, `cloud-front`).
- 각 세션은 서로 겹치지 않는 작업을 서브에이전트로 병렬 처리한다. 같은 파일을 두 에이전트가 동시에 고치지 않게 파일 단위로 나눈다.

## 공개 저장소 규칙 (GitHub public)

- 비밀 값은 커밋하지 않는다. `.env*`(단, `.env.example`은 허용), 토스페이먼츠 시크릿 키, AWS 자격 증명, Cognito 사용자 비밀번호.
- AWS 계정 ID를 코드에 쓰지 않는다. 배포 계정은 `cdk.json`의 `profile`(cloud-class)로 정한다.
- 토스페이먼츠 **시크릿 키**는 Secrets Manager `foodtruck/toss-secret-key`에만 둔다. 사용자가 `scripts/set-toss-secret.sh`(입력값을 화면에 보이지 않게 `read -s`로 받음)로 넣는다. 채팅이나 로그에 출력하지 않는다.
- 토스페이먼츠 **클라이언트 키**는 공개용 키라 배포 시 `config.json`으로 내려준다. 그래도 저장소에는 쓰지 않는다.
- 커밋 전 `git diff --cached`에서 `sk_`, `secret`, 12자리 계정 ID를 확인한다.

## 배포 구성 (CloudFront 하나로 진입)

| 경로 | 원본 |
|------|------|
| `/` (기본) | S3 정적 웹(OAC). SPA라 403/404는 `/index.html`로 |
| `/config.json` | S3, 배포 때 생성(캐시 짧게) |
| `/api/*` | REST API (CloudFront가 `x-api-key` 원본 헤더 추가) |
| `/q/*` | CloudFront Function: `/q/{truckId}` → 302 `/t/{truckId}` (QR 단축 URL) |

WebSocket은 API Gateway WebSocket API 주소(`wss://...`)로 직접 연결한다.

### `/config.json` (프론트엔드가 시작할 때 읽음)

```json
{
  "region": "ap-northeast-2",
  "apiBase": "/api",
  "wsUrl": "wss://xxxx.execute-api.ap-northeast-2.amazonaws.com/prod",
  "userPoolId": "ap-northeast-2_xxxx",
  "userPoolClientId": "xxxx",
  "tossClientKey": "test_gck_...",
  "mock": false
}
```

프론트엔드는 이 파일이 없거나 `"mock": true`이면 모의 API로 동작한다(백엔드 배포 전 개발용).

## 인증 (Cognito)

- 사용자 풀 그룹 `customers`, `owners`, `admins`.
- 고객은 이메일과 비밀번호로 가입하고 이메일 인증 코드로 확인한다. 설계의 휴대전화 인증은 SMS 비용과 한도 때문에 이메일로 바꿨다(보고서에 반영).
- 사업자 계정은 관리 스크립트로 만들고 `owners` 그룹과 `custom:truckId` 속성을 넣는다. 앱 클라이언트는 `custom:truckId`에 쓸 수 없다.
- 프론트엔드는 ID 토큰을 `Authorization: <idToken>` 헤더로 보낸다(Cognito 권한 부여자).
- 시연용 계정은 `scripts/seed.py`가 만들고, 비밀번호는 저장소 밖(`~/.config/foodtruck/demo-accounts.txt`)에 저장한다.

## REST API (`/api` 아래)

| 메서드와 경로 | 권한 | 요청 | 응답 |
|---------------|------|------|------|
| `GET /api/trucks` | 공개(캐시 5초) | | `{"trucks":[{"truckId","name","location","waitMinutes","open"}]}` |
| `GET /api/trucks/{truckId}/menus` | 공개(캐시 5초) | | `{"truck":{...},"menus":[{"menuId","name","price","stock","soldOut","imageUrl"}]}` |
| `POST /api/orders` | customers | 헤더 `Idempotency-Key`, `{"truckId","items":[{"menuId","qty"}],"phone"?}` | `201 {"orderId","status","totalAmount","orderName","customerKey"}`. 품절은 `409 {"code":"SOLD_OUT","menuId"}` |
| `GET /api/orders/{orderId}` | 주문한 고객, 해당 트럭 사업자 | | `{"order":{"orderId","truckId","items","totalAmount","status","createdAt","pickupNumber"},...}` |
| `GET /api/me/orders` | customers | | `{"orders":[...]}` 최신순 |
| `POST /api/orders/{orderId}/payment` | 주문한 고객 | 성공 `{"result":"success","paymentKey","amount"}`, 실패 `{"result":"fail","code","message"}` | `202 {"orderId","status"}` |
| `GET /api/owner/orders?status=` | owners | | 자기 트럭 주문 목록 |
| `PATCH /api/orders/{orderId}/status` | owners(자기 트럭) | `{"status":"COOKING"\|"READY"\|"COMPLETED"}` | `{"orderId","status"}` |
| `PUT /api/trucks/{truckId}/menus/{menuId}` | owners(자기 트럭) | `{"name","price","stock"}` | 저장된 메뉴 |
| `GET /api/admin/stats?date=YYYY-MM-DD` | admins | | `{"byTruck":[{"truckId","orders","revenue"}],"byHour":[{"hour","orders","revenue"}]}` (Athena) |

오류 응답 형식: `{"code":"...","message":"..."}`.

### 응답 세부 규칙 (2026-12-06 확정)

- 목록 응답은 항상 객체로 감싼다: `GET /api/owner/orders` → `{"orders":[...]}`, `GET /api/me/orders` → `{"orders":[...]}`, 최신순.
- 주문 항목은 주문 시점의 이름과 가격을 함께 저장해 돌려준다: `{"menuId","name","qty","unitPrice"}`. 필드 이름은 `price`가 아니라 **`unitPrice`**. 메뉴가 나중에 바뀌어도 주문 내역은 그대로다.
- `pickupNumber`는 결제 완료로 `CONFIRMED`가 될 때 트럭별 순번으로 정해진다. 그 전에는 응답에 없다(프론트엔드는 비어 있을 수 있다고 처리).
- `cancelReason`은 아래 코드 중 하나다. 백엔드는 Step Functions 오류 이름을 이 코드로 바꿔 저장한다.

| 코드 | 상황 |
|------|------|
| `SOLD_OUT` | 재고 예약 실패 |
| `PAYMENT_TIMEOUT` | 결제 대기 시간 초과 |
| `PAYMENT_FAILED` | PG 승인 거절 |
| `PAYMENT_CANCELED` | 고객이 결제창에서 취소 |
| `AMOUNT_MISMATCH` | 결제 금액이 주문 금액과 다름 |
| `CONFIRM_FAILED` | 결제 후 주문 확정 실패(환불됨) |
| `UNKNOWN` | 그 밖의 오류 |

- 결제 대기가 아닌 주문에 `POST /api/orders/{orderId}/payment`를 다시 보내면 `409 {"code":"NOT_AWAITING_PAYMENT","status":"<현재 상태>"}`. 프론트엔드는 '이미 처리됨'으로 보고 상태 화면으로 넘긴다.
- `GET /api/orders/{orderId}`는 **주문한 고객에게만** `customerKey`와 `paymentDeadline`(epoch ms, 결제 대기에 들어갈 때 저장)을 함께 준다. 다른 탭이나 기기에서 결제를 이어 할 때 쓴다. 사업자 응답에는 넣지 않는다.
- 메뉴 화면 재고 갱신은 WebSocket `MENU_STOCK`에 기대지 않는다. 로그인하지 않은 손님도 보도록, 메뉴 화면이 열려 있는 동안 `GET /api/trucks/{truckId}/menus`를 10초마다 다시 읽는다(CloudFront 5초 캐시). `MENU_STOCK`은 로그인한 연결에만 보내는 보조 수단이다.
- 토스 키: **결제위젯 연동 키** 한 쌍(`test_gck_...` 클라이언트 키, `test_gsk_...` 시크릿 키)을 쓴다. 사용자가 `scripts/set-toss-secret.sh`를 직접 실행해 시크릿 키는 Secrets Manager `foodtruck/toss-secret-key`에, 클라이언트 키는 SSM 파라미터 `/foodtruck/toss-client-key`에 넣는다. 배포 때 `config.json`의 `tossClientKey`를 SSM 값으로 채운다.

### 주문 상태

`PENDING`(접수) → `AWAITING_PAYMENT`(결제 대기) → `CONFIRMED`(결제 완료) → `COOKING` → `READY`(픽업 가능) → `COMPLETED`. 실패나 시간 초과는 `CANCELLED`(`cancelReason` 포함).

### 결제 흐름 (토스페이먼츠 결제위젯, 테스트 키)

1. 고객이 `POST /api/orders` → `orderId`, `totalAmount`, `orderName`, `customerKey`를 받는다.
2. 주문 상태가 `AWAITING_PAYMENT`가 되면 프론트엔드가 결제위젯 `requestPayment`를 호출한다. `successUrl=/pay/success`, `failUrl=/pay/fail`.
3. 성공 페이지가 쿼리의 `paymentKey`, `orderId`, `amount`로 `POST /api/orders/{orderId}/payment`를 호출한다.
4. Saga의 결제 승인 단계가 서버에서 토스 승인 API(`/v1/payments/confirm`)를 부르고, 금액이 주문 금액과 다르면 취소한다. 보상 시 토스 취소 API를 부른다.
5. 자동 검증(T-1~T-11)은 `testFlags`가 있을 때 모의 PG를 쓴다.

토스 `orderId` 규칙(6~64자, 영문 대소문자, 숫자, `-`, `_`)에 맞게 주문 ID를 만든다.

## WebSocket (실시간 알림)

- 연결: `wss://.../prod?token=<idToken>`. `$connect`의 Lambda 권한 부여자가 토큰을 검증한다. 고객은 `sub`로, 사업자는 `custom:truckId`로 연결을 등록한다.
- 서버에서 클라이언트로 보내는 메시지:
  - `{"type":"ORDER_STATUS","orderId","truckId","status","pickupNumber","cancelReason"?,"at"}`: 주문한 고객과 해당 트럭 사업자에게 보낸다.
  - `{"type":"NEW_ORDER","order":{...}}`: 결제 완료(`CONFIRMED`) 시 사업자에게 보낸다.
  - `{"type":"MENU_STOCK","truckId","menuId","stock","soldOut"}`: 품절 표시용, 해당 트럭 메뉴를 보는 연결에 보낸다(선택).
- 끊기면 프론트엔드가 지수 백오프로 다시 연결하고, 다시 연결하면 REST로 현재 상태를 한 번 더 읽는다.

## 화면 (프론트엔드)

- 고객: `/` 트럭 목록, `/t/{truckId}` 메뉴와 장바구니, `/checkout` 결제위젯, `/pay/success`, `/pay/fail`, `/orders/{orderId}` 실시간 상태와 픽업 번호, `/me` 내 주문, `/login`, `/signup`.
- 사업자: `/owner` 실시간 주문 보드(새 주문, 조리 중, 픽업 대기), 상태 버튼, `/owner/menu` 가격과 재고 수정.
- 운영자: `/admin` 트럭별, 시간대별 매출(표와 간단한 막대).
- 모바일 우선, 한국어. Vite + React + TypeScript.

## 인프라 범위 (설계 4장 기준)

CloudFront, S3(OAC), CloudFront Functions, WAF(관리형 규칙과 속도 기반 규칙), Cognito, API Gateway REST와 WebSocket, Lambda, Step Functions Standard, DynamoDB와 Streams, EventBridge Pipes와 이벤트 버스, SQS(DLQ, 실패 대상, 수동 환불 대기열), Firehose, S3 분석 버킷, Glue Data Catalog, Athena, Secrets Manager, CloudWatch 경보와 대시보드, X-Ray. 

Route 53은 도메인이 없어 빼고 CloudFront 기본 도메인을 쓴다. 프로비저닝된 동시성은 설정 코드만 두고 기본값 0으로 배포한다(상시 과금).

## 완료 기준

- `cdk deploy` 한 번으로 전체가 올라가고, `tests/run_scenarios.py`가 T-1~T-11과 새 시나리오(인증 거부, WebSocket 수신, Athena 통계)를 통과한다.
- 휴대폰 브라우저로 QR → 로그인 → 주문 → 토스 테스트 결제 → 사업자 화면에 실시간 표시 → 픽업 완료까지 된다.
- 저장소에 비밀 값이 없다.
