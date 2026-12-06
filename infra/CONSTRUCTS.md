# 구성 요소 분할과 구현 계약

`infra/foodtruck_infra/order_saga_stack.py`는 구성 요소를 연결만 한다. 각 구성 요소는 `constructs/` 아래 파일 하나이고,
API·화면 계약은 `docs/PLAN.md`를 따른다. 이 문서는 구성 요소끼리의 내부 계약이다.

## 파일 담당

| 담당 | 인프라 파일 | Lambda 코드(`backend/functions/`) |
|------|-------------|------------------------------------|
| 통합(cloud-impl 본 세션) | `order_saga_stack.py`, `constructs/base.py`, `data.py`, `events.py`, `saga.py` | `common.py`, `reserve_inventory.py`, `release_inventory.py`, `wait_for_payment.py`, `confirm_order.py`, `cancel_order.py` |
| auth/api | `constructs/auth.py`, `constructs/api.py` | `create_order.py`, `get_order.py`, `update_status.py`, `inventory_admin.py`, `payment_callback.py`, 새 함수(`list_trucks.py`, `get_menus.py`, `my_orders.py`, `owner_orders.py` 등) |
| realtime | `constructs/realtime.py` | `notify.py`, `ws_*.py`, `jwt_verify.py` |
| hosting | `constructs/hosting.py`, `waf_stack.py`, `infra/app.py`, `infra/cloudfront-functions/` | 없음 |
| payments | `constructs/payments.py`, `scripts/set-toss-secret.sh` | `pg.py`, `process_payment.py`, `refund_payment.py` |
| analytics/observability | `constructs/analytics.py`, `constructs/observability.py` | `admin_stats.py` |

- 남의 파일은 고치지 않는다. `common.py`가 더 필요하면 자기 모듈(예: `api_util.py`)을 만든다.
- 연결 방식(생성자 인자)을 바꿔야 하면 `order_saga_stack.py`에서 **자기 구성 요소 블록(`# ── 이름 ──` 아래)만** 고치고 보고에 적는다.

## 주문 항목(Orders 테이블, pk=`ORDER#{orderId}`)

`orderId`, `customerId`(Cognito `sub`), `truckId`, `eventId`, `items`(`menuId`, `qty`, `unitPrice`, `name`),
`totalAmount`, `orderName`, `status`, `stage`, `pickupNumber`(확정 때), `cancelReason`, `createdAt`(ms), `expiresAt`(s), `testFlags`.
전화번호는 넣지 않는다(Contacts 테이블). GSI: `byCustomer`(customerId, createdAt), `byTruck`(truckId, createdAt).

상태: `PENDING` → `AWAITING_PAYMENT`(wait_for_payment가 바꿈) → `CONFIRMED`(confirm_order, 픽업 번호 부여)
→ `COOKING` → `READY` → `COMPLETED`. 실패는 `CANCELLED` + `cancelReason`(Step Functions 오류 이름).

Inventory 테이블: 트럭 목록 `pk=TRUCKS, sk=TRUCK#{truckId}`(`name`, `location`, `waitMinutes`, `open`),
메뉴 `pk=TRUCK#{truckId}, sk=MENU#{menuId}`(`name`, `price`, `stock`, `imageUrl`), 예약 `sk=RESERVATION#{orderId}`,
픽업 카운터 `sk=PICKUP#{YYYYMMDD}`.

## 인증

- 그룹: `customers`, `owners`, `admins`, `testers`(검증 스크립트용 고객). 사업자는 `custom:truckId`.
- REST: `Authorization: <ID 토큰>` + Cognito 사용자 풀 권한 부여자. 공개 경로(`GET /api/trucks`, `GET /api/trucks/{id}/menus`)만 권한 부여자 없음.
- Lambda에서 호출자: `common.caller(event)` → `{"sub","email","groups","truckId"}`, `common.owns_truck`, `common.is_admin`.
- 메뉴 PUT과 상태 PATCH는 자기 트럭 사업자 **또는 admins** 허용(검증 스크립트가 운영자 토큰으로 임의 트럭 메뉴를 만든다).
- `testFlags`는 `common.can_use_test_flags(who)`가 참일 때만 주문에 저장한다. 아니면 버린다.
- 오류 응답은 `common.error(status, code, message)` → `{"code","message"}`.

## 결제

- 결제 콜백 본문: 성공 `{"result":"success","paymentKey","amount"}`. Saga에 `{"paymentKey","amount"}`로 넘긴다.
- `process_payment`: 금액 대조 후 `pg.approve`. 주문의 `testFlags`가 비어 있지 않으면 모의 PG, 비어 있으면 토스 실제 호출.
  검증 스크립트는 항상 `testFlags: {"mockPg": true, ...}`를 보낸다.
- 오류 이름(Step Functions 재시도·보상 기준): `PaymentDeclined`, `AmountMismatch`, `RefundFailed`. 바꾸지 않는다.

## 이벤트

주문 이벤트 버스(`events.py`)의 이벤트는 `source=foodtruck.orders`, `detail-type=OrderStatusChanged`,
`detail`은 DynamoDB 스트림 레코드 그대로(`detail.dynamodb.NewImage/OldImage`, DynamoDB JSON)다.

## CloudFront와 REST API

- REST 스테이지 이름 `v1`. API 경로는 모두 `/api` 아래(`api.root.add_resource("api")`). CloudFront `/api/*` → 원본 경로 `/v1`.
- CloudFront는 GET/HEAD 요청의 `Authorization` 헤더를 **캐시 정책에 넣어야만** 원본에 넘긴다.
  인증이 필요한 GET이 있는 동작에는 TTL 0~1초 + `Authorization` 헤더를 캐시 키에 넣은 정책을 쓴다(`CACHING_DISABLED`로는 안 넘어간다).
- 원본 헤더 `x-api-key`는 `Api.origin_key_value`.

## 작업 규칙(서브에이전트)

- AWS 호출 금지(배포·테스트는 본 세션이 한다). 확인은 `cdk synth`와 `python3 -m py_compile`까지.
- worktree에서는 `infra/.venv`, `infra/node_modules`가 없으므로 본 저장소 것을 심볼릭 링크로 쓴다.
- 비밀 값, 12자리 계정 ID를 코드에 쓰지 않는다.
