# 프론트엔드 (Vite + React + TypeScript)

축제 푸드트럭 주문 앱의 웹 화면이다. 계약(API, WebSocket, `/config.json`)은 `../docs/PLAN.md`를 따른다.

## 실행

```bash
npm install
npm run dev        # http://localhost:5173
npm run build      # 타입 검사 후 dist/ 생성
npm run typecheck
```

## 모드

시작할 때 `/config.json`을 읽는다. 파일이 없거나 `"mock": true`이면 **모의 모드**로 동작한다. 저장소의 `public/config.json`은 모의 모드용이고 키는 비어 있다. 실제 값은 배포 때 S3에 생성된다(저장소에 쓰지 않는다).

### 모의 모드로 시연하기

- 로그인 화면의 빠른 로그인 버튼을 쓴다. 이메일로 역할이 정해진다: `owner1@...` 사업자(truck-01), `admin@...` 운영자, 그 밖은 고객. 가입 인증 코드는 `123456`.
- 탭 두 개를 열어 하나는 고객, 하나는 사업자(`owner1@demo.kr`)로 로그인하면 주문이 실시간으로 넘어간다. 모의 데이터는 localStorage에 있고, 로그인은 탭마다 따로다.
- 흐름: 트럭 선택 → 메뉴 담기 → 결제(모의 성공/실패 버튼) → 사업자 보드에서 조리 시작 → 조리 완료 → 픽업 완료.
- 품절: 불꽃 닭꼬치의 "치즈 닭꼬치"는 재고 2개라 3개 이상 주문하면 409 SOLD_OUT. "레몬 에이드"는 처음부터 품절.
- 결제 시간 제한은 3분. 결제 화면의 "결제 시간 초과 시뮬레이션"으로 바로 확인할 수 있다.
- 모의 데이터 초기화: 개발자 도구에서 localStorage의 `ft-mock-state-v1`을 지운다.

### 실제 백엔드에 로컬에서 붙기

`public/config.json`을 배포된 값으로 잠시 바꾸고(커밋하지 말 것) `API_PROXY_TARGET=https://<CloudFront 도메인> npm run dev`로 띄운다. `/api`가 CloudFront로 프록시된다.

## 구조

| 경로 | 내용 |
|------|------|
| `src/config.ts` | `/config.json` 읽기, 모의 모드 판단 |
| `src/api.ts` | REST 클라이언트(ID 토큰 헤더, `Idempotency-Key`), 모의 서버 분기 |
| `src/ws.ts` | WebSocket(토큰 쿼리, 지수 백오프 재연결, 재연결 시 재조회 신호) |
| `src/auth.ts` | Cognito 사용자 풀(amazon-cognito-identity-js)과 모의 인증 |
| `src/mock/` | 메모리 모의 서버와 시드 데이터 |
| `src/pages/` | 고객(`customer/`), 사업자(`owner/`), 운영자(`admin/`), 인증(`auth/`) 화면 |

## 결제

토스페이먼츠 결제위젯 SDK v2(`@tosspayments/tosspayments-sdk`). 클라이언트 키는 `config.json`의 `tossClientKey`에서만 읽는다. 결제 금액은 서버가 준 `totalAmount`만 쓰고, 승인은 서버가 한다(시크릿 키는 브라우저에 없다).

## 부하 시연 녹화

- **운영자 실시간 현황:** `/admin/live`. `GET /api/admin/live`를 5초마다 읽어 주문·결제 완료·취소·매출, 분당 주문, 최근 5분 흐름, 트럭별 현황과 품절 메뉴를 보여 준다.
- **창 배치:** `scripts/demo-windows.sh`. 주소창 없는 Chrome 앱 창으로 고객 메뉴, 사업자 보드, 운영자 현황, CloudWatch 대시보드를 한 화면에 나란히 띄운다. 역할마다 따로 된 Chrome 프로필(`~/.config/foodtruck/chrome-demo/`)을 써서 로그인이 섞이지 않는다. 배포 주소와 대시보드 주소는 환경 변수(`DEMO_SITE`, `DEMO_CLOUDWATCH_URL`)로만 넘긴다.
- **녹화:** `scripts/record.sh <파일.mov> [화면 번호]`. Ctrl+C로 끝낸다.
- **모의 연습:** `VITE_MOCK=1 npm run dev`로 띄우면 `config.local.json`을 건너뛰고 모의 모드로 열린다. 운영자 현황의 모의 도구에서 "1분에 200건"을 누르면 가상 주문이 쏟아진다.
