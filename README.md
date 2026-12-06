# 푸드트럭 주문·실시간 픽업 플랫폼

대학 축제의 푸드트럭 주문과 실시간 픽업을 처리하는 서버리스·이벤트 기반 웹 서비스다. 고객은 트럭의 QR 코드로 들어와 주문하고 토스페이먼츠 결제위젯으로 결제한다. 결제와 재고는 AWS Step Functions Saga로 묶어 일관성을 지키고, 주문 상태가 바뀌면 이벤트로 퍼져 사업자 보드, 고객 화면, 운영 통계에 반영된다.

- 리전: 서울(`ap-northeast-2`). CloudFront용 WAF(`us-east-1`)는 부하 검증 뒤 비용 때문에 내렸고 `-c enableWaf=true`로 다시 켠다
- 인프라: AWS CDK(Python) 한 앱, 스택 하나(`FoodtruckOrderSaga`)로 전체 배포
- 백엔드: Lambda(Python 3.13, ARM64) / 프론트엔드: Vite + React + TypeScript(모바일 우선)

## 시연 영상

고객 메뉴, 사업자 보드, 운영자 실시간 현황, CloudWatch 대시보드가 부하 시나리오 L-1~L-5 동안 실시간으로 따라가는 장면(2분 14초, 1080p).

https://github.com/user-attachments/assets/4498b2f6-29a4-41c5-8175-62577da204b9

## 최종 구성도

![최종 AWS 아키텍처](docs/images/architecture.png)

요청은 다음 순서로 흐른다.

1. **진입**: 모든 HTTP 요청은 CloudFront 하나로 들어온다. 화면은 S3(OAC)에서, `/api/*`는 API Gateway REST API로 간다. CloudFront가 원본 요청에만 API 키를 붙이므로 API Gateway 주소로 직접 부르면 403이다.
2. **주문 Saga**: 주문 Lambda가 Step Functions Standard 실행을 시작한다. 재고 예약 → 결제 대기(작업 토큰) → 결제 승인(토스 승인 API) → 주문 확정 순서로 진행하고, 어느 단계든 실패하면 환불 → 재고 복구 → 주문 취소 순서로 보상한다. 환불까지 실패하면 SQS 수동 환불 대기열로 보낸다.
3. **주문 이후 처리**: 주문 테이블의 DynamoDB Streams를 EventBridge Pipes가 상태 변경만 걸러 이벤트 버스로 보낸다. 버스의 규칙 세 개가 각각 실시간 알림(WebSocket), 운영자 실시간 집계(DynamoDB 카운터), 통계 적재(Firehose → S3 → Glue → Athena)로 나눠 보낸다.
4. **실시간 알림**: 브라우저는 API Gateway WebSocket API에 직접 연결하고(Cognito ID 토큰으로 인증), 알림 Lambda가 `postToConnection`으로 상태를 밀어 준다.

## 주요 기능과 화면

| 사용자 | 흐름 |
|--------|------|
| 고객 | QR(`/q/{truckId}`) → 트럭 메뉴와 장바구니 → 토스 결제위젯 결제 → 주문 상태를 실시간으로 받고 픽업 번호 확인 → 내 주문 목록 |
| 사업자 | 실시간 주문 보드(새 주문 / 조리 중 / 픽업 대기), 상태 버튼, 메뉴 가격·재고 수정 |
| 운영자 | 실시간 현황(이벤트로 바로 쌓는 오늘 집계, 5초 갱신), 트럭별·시간대별 매출 통계(Athena) |

가입은 이메일 인증 코드로 한다. 권한은 Cognito 그룹(`customers`, `owners`, `admins`, `testers`)으로 나누고, 사업자는 계정에 묶인 자기 트럭만 다룰 수 있다.

**결제와 픽업 번호**: 토스 결제위젯(테스트 환경)으로 결제하면, 고객 화면에 픽업 번호가 뜨는 것과 동시에 사업자 보드에 같은 주문이 새 주문으로 들어온다.

<p>
  <img src="docs/images/screen-payment-widget.png" alt="고객 결제 화면(토스 결제위젯)" width="240">
  &nbsp;
  <img src="docs/images/screen-payment-owner.png" alt="결제 완료 후 고객 화면과 사업자 보드" width="560">
</p>

**운영자 실시간 현황**: 부하 시연(L-3) 중 화면이다. 주문 939건, 결제 완료 807건, 취소 106건이 몇 초 안에 반영된다.

<img src="docs/images/screen-admin-live.png" alt="운영자 실시간 현황(부하 시연 중)" width="720">

## 아키텍처 요약

| 서비스 | 역할 |
|--------|------|
| Amazon CloudFront | 단일 진입점. 정적 화면, `/config.json`, `/api/*` 프록시. 공개 메뉴 조회는 5초 캐시 |
| Amazon S3 (OAC) | 정적 웹 호스팅. 공개 접근을 막고 CloudFront만 읽음 |
| CloudFront Functions | `/q/{truckId}` QR 단축 주소를 메뉴 화면으로 302, SPA 경로를 `index.html`로 바꿈 |
| Amazon Cognito | 사용자 풀(이메일 인증), 그룹 4개, 가입 확인 후 `customers` 그룹 자동 추가 트리거 |
| API Gateway REST API | 주문·결제 콜백·사업자·운영자 API. Cognito 권한 부여자, CloudFront 전용 API 키, 스로틀(초당 50, 버스트 100) |
| API Gateway WebSocket API | 실시간 알림 연결. `$connect`에서 Lambda 권한 부여자가 ID 토큰 검증 |
| AWS Lambda | API, Saga 단계, 알림, 집계, 통계 조회 함수(Python 3.13, ARM64) |
| AWS Step Functions (Standard) | 주문 Saga. 작업 토큰으로 결제를 기다리고, 실패 시 보상 경로 실행 |
| Amazon DynamoDB + Streams | 주문, 재고, 결제, 멱등 키, 알림 기록, 연락처, WebSocket 연결, 실시간 카운터. 주문 테이블만 Streams 사용 |
| Amazon EventBridge Pipes + 이벤트 버스 | 주문 Streams에서 상태 변경만 걸러 버스로 보내고, 규칙으로 알림·집계·통계에 분배 |
| Amazon SQS | 규칙 전달 실패 DLQ, 알림 Lambda 실패 대상, 환불 실패 시 수동 환불 대기열 |
| Amazon Data Firehose | 개인정보를 뺀 주문 이벤트를 S3에 적재 |
| Amazon S3 (분석 버킷) | 날짜(`dt`)로 나눈 주문 이벤트, Athena 결과 |
| AWS Glue Data Catalog | 분석 테이블 정의. 파티션 투영으로 크롤러 없이 조회 |
| Amazon Athena | 운영자 통계 쿼리(전용 작업 그룹, 쿼리당 스캔 상한) |
| AWS Secrets Manager | 토스페이먼츠 시크릿 키 |
| AWS Systems Manager Parameter Store | 토스페이먼츠 클라이언트 키(공개용, 배포 때 `config.json`으로 내려감) |
| Amazon CloudWatch | 경보(대기열 적재, API 5xx, Saga 시간 초과, 보상 함수 오류, 통계 적재 지연), 운영·부하 시연 대시보드, 로그 |
| AWS X-Ray | Lambda, Step Functions, REST API 분산 추적 |
| AWS WAF (선택) | CloudFront 웹 ACL: IP별 `/api/` 속도 제한 + AWS 관리형 규칙 2종. 구현하고 L-5로 차단을 검증한 뒤, 고정 비용 때문에 운영 중인 배포에서는 뺐다. `-c enableWaf=true`로 다시 켠다 |

보안과 데이터 처리에서 지킨 것:

- **금액은 서버가 계산**한다. 클라이언트 가격은 받지 않고, 결제 승인 단계에서 PG 금액이 주문 금액과 다르면 취소한다(T-11).
- **멱등 키**(`Idempotency-Key`)로 같은 주문 요청이 여러 번 와도 주문·결제는 한 번만 생긴다(T-5, L-2).
- **전화번호는 Streams가 없는 `Contacts` 테이블에 따로** 둔다. 주문 이벤트와 분석 버킷으로 개인정보가 흘러가지 않고, 조회 응답에는 마스킹된 값만 나간다.
- **비밀 값은 저장소에 없다.** 토스 시크릿 키는 Secrets Manager, CloudFront 원본용 API 키는 배포 중 커스텀 리소스가 읽어 넣는다.
- 주문·결제·알림 기록은 TTL(기본 30일)로 지워진다.

## 검증 결과 요약

배포된 서비스에 CloudFront를 거쳐 실제 요청을 보내 확인했다. 결과 원본은 [`docs/verification/`](docs/verification/)에 있다.

### 기능·장애 시나리오 T-1 ~ T-15 (16개 모두 통과)

결과: [`integrated-T1-T15-20261206.json`](docs/verification/integrated-T1-T15-20261206.json) (16/16). 초기 기준선은 [`baseline-T1-T11-20261206.json`](docs/verification/baseline-T1-T11-20261206.json).

| ID | 시나리오 | 확인한 것 |
|----|----------|-----------|
| T-1 | 정상 주문 | 확정·픽업 번호, 서버가 계산한 금액, 상태마다 알림 정확히 1번, 전화번호 마스킹 |
| T-2 | 재고 1개에 10명 동시 주문 | 1건만 결제 단계, 나머지 9건 품절, 재고 음수 없음 |
| T-3 | PG 승인 실패 | 주문 취소, 재고 복구, 예약 기록 정리 |
| T-3b | 결제창에서 고객이 취소 | 주문 취소(`PAYMENT_CANCELED`), 재고 복구 |
| T-4 | 결제 시간 초과 | 자동 취소, 재고 복구, 늦은 결제 요청 409 |
| T-5 | 같은 멱등 키 동시 3회 | 주문 1건, 재고 1개 차감, 결제 1건 |
| T-6 | 결제 후 확정 실패 | 환불(`REFUNDED`), 재고 복구 |
| T-7 | 알림 Lambda 오류 | 알림이 실패해도 주문은 확정 |
| T-8 | 확정 실패 + 환불도 실패 | 결제는 승인 상태로 남아 수동 환불 대상(대기열로 보냄), 재고 복구 |
| T-9 | 재고 예약 직후 시간 초과 재시도 | 재시도해도 재고 1개만 차감 |
| T-10 | API Gateway 직접 호출 | 운영자 토큰이 있어도 403, CloudFront 경유는 200 |
| T-11 | 결제 금액 위변조 | 금액 불일치로 취소, 승인 기록 없음 |
| T-12 | 로그인 없이 호출 | 401, 공개 조회만 200 |
| T-13 | 남의 주문·남의 트럭 접근 | 고객·사업자·통계 모두 403 |
| T-14 | WebSocket 실시간 알림 | 잘못된 토큰 거부, 고객은 확정 상태, 사업자는 새 주문 수신 |
| T-15 | 운영 통계 | EventBridge → Firehose → S3 → Athena 집계 금액 일치 |

### 부하 시나리오 L-1 ~ L-5 (모두 통과)

요약: [`load/summary-20261206.json`](docs/verification/load/summary-20261206.json). 실행 방법은 [`tests/load/README.md`](tests/load/README.md).

| ID | 시나리오 | 결과 |
|----|----------|------|
| L-1 | 재고 10개 메뉴에 동시 주문 50건 | 확정 10건, 품절 40건, 초과 판매 0, 최종 재고 0 |
| L-2 | 같은 멱등 키로 20번 연타 | 주문 1건, 결제 1건, 재고 1개만 차감 |
| L-3 | 분당 300건 × 3분(900건) | 주문 생성 p50 116 ms, p95 138 ms, p99 208 ms, 오류율 0 %, 429 0건. 결제하지 않은 104건은 시간 초과로 모두 자동 취소되고 재고 복구 |
| L-4 | 결제하지 않은 주문 | 재고 5 → 1(예약) → 4(자동 복구), 늦은 결제 409 |
| L-5 | 한 IP에서 한도 이상 요청 | WAF 속도 규칙이 403으로 차단, 약 62초 뒤 풀림 |

L-3의 실제 API 요청량은 초당 약 9~10건이었다. 전송 구간 182.7초 동안 주문 생성 900건과 결제 콜백 796건 등 1,699건을 보내 평균 초당 9.3건이었고, CloudWatch의 1분 단위 최대치는 분당 588건(초당 약 9.8건)이었다. API 스로틀(초당 50) 아래라 429가 나오지 않았다. 스로틀 한도 자체를 넘기는 시험은 아니다.

## 저장소 구조

```
.
├── infra/                  AWS CDK(Python) 앱
│   ├── app.py              스택 구성(본 스택, 선택적 WAF 스택)
│   ├── foodtruck_infra/    본 스택과 구성 요소별 construct(constructs/*.py), WAF 스택
│   ├── cloudfront-functions/  QR 단축 주소, SPA 경로 처리
│   └── CONSTRUCTS.md       구성 요소끼리의 내부 계약
├── backend/functions/      Lambda 코드(API, Saga 단계, 알림, 집계, 통계)
├── frontend/               고객·사업자·운영자 웹(Vite + React + TypeScript)
├── scripts/                시드 데이터, 토스 키 등록, 시험 데이터 정리, WAF 한도 변경
├── tests/                  검증 시나리오(run_scenarios.py), 부하 시나리오(load/)
└── docs/
    ├── PLAN.md             API·WebSocket·화면 계약, 부하 시연 계획
    ├── verification/       검증·부하 결과 JSON
    └── images/             README 그림
```

## 배포 방법

준비물: AWS CLI 프로필(`infra/cdk.json`과 `scripts/`는 프로필 이름 `cloud-class`를 쓴다. 다른 이름이면 바꾼다), Python 3, Node.js.

```bash
# 1) 인프라 의존성
cd infra
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt boto3 "botocore[crt]"   # scripts/용(crt는 aws login 자격 증명을 읽을 때 필요)
npm ci

# 2) 프론트엔드 빌드 (frontend/dist는 커밋하지 않으므로 배포 전에 반드시 만든다)
cd ../frontend
npm ci
npm run build

# 3) 배포
cd ../infra
npx cdk bootstrap                         # 계정·리전마다 처음 한 번
npx cdk deploy FoodtruckOrderSaga
# WAF까지 켜려면(us-east-1 WAF 스택도 함께 배포된다):
# npx cdk deploy FoodtruckOrderSaga -c enableWaf=true

# 4) 시연 데이터와 계정 (저장소 루트에서)
cd ..
infra/.venv/bin/python scripts/seed.py
```

- `seed.py`는 트럭 4대(시연 트럭 포함)와 메뉴, 고객·검증용·사업자·운영자 계정을 만든다. 비밀번호는 저장소 밖 사용자 설정 폴더의 파일(권한 600)에만 쓰고 화면에는 출력하지 않는다.
- 토스페이먼츠 테스트 키는 `scripts/set-toss-secret.sh`로 넣는다(입력이 화면에 보이지 않음). 시크릿 키는 Secrets Manager, 클라이언트 키는 SSM 파라미터에 들어가고, 클라이언트 키를 `config.json`에 반영하려면 `npx cdk deploy FoodtruckOrderSaga`를 한 번 더 실행한다.
- 결제 대기 시간은 기본 600초다. `-c paymentTimeoutSeconds=300`처럼 바꿀 수 있다.

검증과 정리:

```bash
# 기능·장애 시나리오(T-1~T-15). 주소는 cdk deploy 출력의 CloudFrontUrl, ApiUrl
python3 tests/run_scenarios.py <CloudFrontUrl> --direct <ApiUrl>

# 부하 시나리오(L-1~L-5): tests/load/README.md 참고
python3 tests/load/run_load.py <CloudFrontUrl> L-1 --orders 50 --stock 10

# 시험 데이터 정리: 기본은 건수만 보여 주는 dry-run, --apply로 실제 삭제
infra/.venv/bin/python scripts/reset_demo.py
infra/.venv/bin/python scripts/reset_demo.py --apply

# 전체 삭제
cd infra && npx cdk destroy --all
```

## 설계와 구현의 차이

| 설계 | 구현 | 이유 |
|------|------|------|
| 휴대전화 인증 | 이메일 인증 코드 | SMS 비용과 발송 한도. Cognito 기본 메일 발신을 쓴다 |
| Route 53 사용자 도메인 | CloudFront 기본 도메인 | 도메인이 없음 |
| 주문 API 프로비저닝된 동시성 | 설정 코드만 두고 기본 0 | 상시 과금. 필요할 때 `-c provisionedConcurrency=N` |
| CloudFront에 WAF 상시 적용 | 구현·검증(L-5) 후 운영 배포에서 제외 | 웹 ACL과 규칙의 월 고정 비용. `-c enableWaf=true`로 다시 켠다 |
| 결제 대기 5분 | 기본 10분, 주문마다 지정 가능 | 휴대폰 카드 앱 인증까지 고려. 검증 스크립트는 주문별 60초 |
| 실시간 알림 | WebSocket 전송 + `Notifications` 테이블 기록 | 이벤트가 두 번 전달돼도 기록을 먼저 확인해 한 번만 보내고, 검증에서 상태별 알림 횟수를 확인 |
| 결제 | 토스페이먼츠 결제위젯 테스트 키로 실제 승인·취소 API 호출. 자동 검증과 부하 시험은 모의 PG | 실결제 없이 전체 흐름 확인, 부하 시험이 외부 PG를 부르지 않게 함 |
