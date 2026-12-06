# 부하 시연 스크립트 (L-1 ~ L-5)

`docs/PLAN.md`의 '부하 시연' 시나리오를 배포된 서비스(CloudFront `/api`)에 실행한다. 표준 라이브러리만 쓰므로 `python3`만 있으면 된다.

```
python3 tests/load/run_load.py <CloudFrontUrl> [공통 옵션] <L-1|L-2|L-3|L-4|L-5> [시나리오 옵션]
python3 tests/load/run_load.py <CloudFrontUrl> L-3 --help      # 시나리오 옵션 보기
```

- 로그인은 `tests/run_scenarios.py`와 같다. `<CloudFrontUrl>/config.json`의 Cognito 설정과 `~/.config/foodtruck/demo-accounts.txt`의 `tester`(주문·결제), `admin`(메뉴 준비) 계정을 쓴다.
- 주문은 `testFlags.mockPg`(모의 PG)로 보내므로 토스를 부르지 않는다. `testFlags.mockPgDelayMs`(기본 1500)로 모의 승인 지연을 넣고, `testFlags.paymentTimeoutSeconds`(기본 60, `0`이면 서버 기본 600초)로 결제 대기 시간을 줄인다.
- 기본 트럭은 `truck-demo`다(사업자 보드에 모의 PG 주문이 보이는 시연 트럭). 다른 트럭은 `--truck`으로 준다.
- 시나리오가 쓰는 메뉴는 운영자 토큰으로 `PUT /api/trucks/{truck}/menus/{menuId}`를 불러 만든다(재고를 덮어쓴다).

| 시나리오 | 메뉴 ID | 재고 |
|----------|---------|------|
| L-1 | `l1-limited` (한정 메뉴) | `--stock`(10) |
| L-2 | `l2-idem` | `--stock`(100) |
| L-3 | `l3-a`, `l3-b`, `l3-c` | 메뉴마다 `--stock`(100000) |
| L-4 | `l4-timeout` | `--stock`(5) |

## 안전장치

- `--max-rps`(기본 20): 모든 API 요청이 거치는 토큰 버킷의 초당 상한. `--burst`(기본 50)는 한꺼번에 보낼 수 있는 양이다. L-1의 동시 주문 수가 `--burst`보다 크면 넘는 만큼은 상한 속도로 나뉘어 나간다.
- 예상 요청이 100건을 넘으면 `계속할까요? [y/N]`을 묻는다. 터미널이 아니면 멈추며, `--yes`로 건너뛴다.
- 결과 JSON에는 토큰과 비밀번호를 남기지 않는다(주문 ID와 상태 코드, 지연 시간만).

## 결과 파일

실행할 때마다 `docs/verification/load/<시나리오>-<YYYYmmdd-HHMMSS>.json`을 쓴다(`--out`으로 폴더 변경). 내용은 시나리오, 파라미터, 시작·종료 시각(KST), 확인 항목별 통과 여부(`checks`, `pass`), 건수(`counts`), 소요 시간(`timings`), 엔드포인트별 상태 코드와 지연 p50/p95/p99(`http`)다. 시험 실행은 `--out tests/results/load`(gitignore 대상)로 따로 둔다.

403은 본문으로 나눠 센다. `{"code":...}`는 앱 거절(`app403`), `{"message":"Forbidden"}`은 API Gateway 거절(`apigw403`), JSON이 아닌 CloudFront 오류 페이지는 WAF 차단(`waf403`)이다. 429는 API Gateway 스로틀(`throttle429`)이다.

## 시나리오

### L-1 재고 경합: 재고 10개에 동시 주문 50건

```
python3 tests/load/run_load.py https://d2rnajltkjsazq.cloudfront.net L-1 --orders 50 --stock 10 --yes
```

50개 스레드가 장벽에서 모였다가 한꺼번에 `POST /api/orders`를 보낸다. 접수된 주문은 `PENDING`을 벗어날 때까지 조회해 결제 단계(`AWAITING_PAYMENT`)와 Saga 품절 취소(`CANCELLED/SOLD_OUT`)로 나누고, 결제 단계 주문만 모의 결제한다. 그동안 재고를 1초마다 읽는다.

기대 결과: 결제 단계 정확히 10건 → 모두 `CONFIRMED`, 나머지 40건은 `409 SOLD_OUT`(사전 확인에서 거절) 또는 Saga `SOLD_OUT` 취소, 결제 기록 10건, 재고 표본 중 음수 없음, 최종 재고 0. 동시에 들어오면 사전 확인을 모두 통과해 대부분 Saga 취소로 나온다(최종 판정은 재고 트랜잭션).

### L-2 멱등 키 연타: 같은 키로 20번

```
python3 tests/load/run_load.py https://d2rnajltkjsazq.cloudfront.net L-2 --repeats 20 --pay-repeats 3
```

같은 `Idempotency-Key`와 같은 본문으로 20건을 동시에 보낸 뒤, 그 주문에 결제 콜백도 3번 동시에 보낸다(결제 버튼 연타).

기대 결과: 응답 모두 2xx(201 한 건, 나머지는 200 `duplicate`), 주문 ID 1개, 결제 콜백은 202 한 건 이상과 나머지 409, 결제 기록 1건(APPROVED), 재고 1개만 차감.

### L-3 지속 부하: 분당 N건을 M분간

```
# 12/8 권장: 분당 300건 × 3분(주문 900건), 10%는 결제하지 않음
python3 tests/load/run_load.py https://d2rnajltkjsazq.cloudfront.net --max-rps 30 L-3 --rate 300 --minutes 3 --unpaid-ratio 0.1 --yes
```

주문을 일정한 간격(60/`--rate`초)으로 내보낸다. 결제할 주문은 1~4초(`--pay-delay`) 뒤 모의 결제 콜백을 보내고, 아직 `PENDING`이라 409가 오면 1초 뒤 다시 보낸다. `--unpaid-ratio`만큼은 결제하지 않고 둔다(결제 대기 시간이 지나면 L-4처럼 취소되고 재고가 돌아온다). 10초마다 진행 상황을 찍고, 전송이 끝나면 15초 뒤 모든 주문의 최종 상태를 읽는다. `--wait-unpaid`를 주면 미결제 주문의 시간 초과까지 기다려 `PAYMENT_TIMEOUT`도 확인한다.

결과: `POST /orders`와 결제 콜백의 지연 p50/p95/p99, 상태 코드 분포(429, WAF 403 포함), 주문 결과(`CONFIRMED`, `AWAITING_PAYMENT`, `CANCELLED/...`) 건수, 실제 달성 속도. 통과 조건은 계획한 주문을 모두 보냄, 주문 생성 5xx 0, WAF 차단 0, 결제가 받아들여진 주문은 모두 `CONFIRMED`다. 429는 실패로 치지 않고 건수로 보여 준다(API 스로틀은 초당 50, 버스트 100). 화면 쪽 지표(Lambda 동시 실행, Saga 성공과 실패)는 CloudWatch 대시보드에서 본다.

요청량: 주문 1건에 생성 1, 결제 1~2, 최종 조회 1~2건이라 약 3.5건이다. 분당 300건이면 5분 창에 약 3천~5천 건이므로 **L-3 동안 WAF 한도를 20000으로 올린다**(아래 순서).

### L-4 결제 시간 초과 후 재고 복구

```
python3 tests/load/run_load.py https://d2rnajltkjsazq.cloudfront.net --payment-timeout 60 L-4 --unpaid 3 --paid 1 --stock 5 --yes
```

재고 5개 메뉴에 주문 4건을 넣고 1건만 결제한다. 결제 대기 시간(60초)이 지나면 나머지 3건이 취소되는지와 재고가 돌아오는지를 5초마다 본다.

기대 결과: 결제 대기 중 재고 5 → 1, 결제한 1건 `CONFIRMED`, 미결제 3건 `CANCELLED/PAYMENT_TIMEOUT`, 재고 1 → 4로 자동 복구(약 60~70초 뒤), 시간 초과 뒤 늦은 결제 콜백은 409. 결과 JSON의 `stockSamples`가 재고 변화 시간표다.

### L-5 WAF 속도 기반 차단

```
python3 tests/load/run_load.py https://d2rnajltkjsazq.cloudfront.net L-5 --dry-run                # 계획만 출력
python3 tests/load/run_load.py https://d2rnajltkjsazq.cloudfront.net L-5 --count 1500 --rate 20 --waf-limit 1000 --probe-recovery --yes
```

한 IP에서 `GET /api/trucks?v=l5`(CloudFront가 캐시하는 공개 조회라 백엔드 부담이 없다. WAF는 캐시보다 앞에서 센다)를 초당 20건 보낸다. 첫 WAF 403이 나오면 몇 번째 요청, 몇 초 뒤였는지 찍고, 403이 30건(`--stop-after-blocked`) 쌓이면 멈춘다. `--probe-recovery`는 그 뒤 30초마다 1건씩 보내 차단이 풀리는 시점을 기록한다(최대 10분).

기대 결과: 누적 1000건을 넘긴 뒤 WAF 집계 지연(보통 수십 초)을 거쳐 403이 나온다(초당 20건이면 시작 후 약 60~90초). 403 본문은 CloudFront 오류 페이지라 앱의 `{"code":...}`와 다르다. 차단은 IP 단위라 **같은 IP의 다른 화면(녹화 중인 브라우저 포함)도 몇 분간 `/api/`가 막힌다.** L-5는 반드시 마지막에, 가능하면 녹화 브라우저와 다른 회선(휴대폰 테더링 등)에서 돌린다.

## 12/8 실행 순서

1. `scripts/reset_demo.py`로 시험 데이터 정리(dry-run 먼저).
2. WAF 한도 올리기: `cd infra && npx cdk deploy FoodtruckOrderWaf -c wafRateLimit=20000` (웹 ACL만 바뀌고 ARN은 그대로다).
3. L-1 → L-2 → L-3 → L-4 순서로 실행(위 명령).
4. WAF 한도 되돌리기: `cd infra && npx cdk deploy FoodtruckOrderWaf -c wafRateLimit=1000`. 반영까지 1~2분 기다린다.
5. L-5 실행(다른 회선 권장).

리허설 전 작은 규모로 먼저 확인할 때는 `--truck truck-load-test --out tests/results/load`를 붙이고 L-1 `--orders 8 --stock 2`, L-2 `--repeats 5`, L-3 `--rate 10 --minutes 1`, L-4 `--payment-timeout 30 --unpaid 2`, L-5 `--dry-run`으로 돌린다.
