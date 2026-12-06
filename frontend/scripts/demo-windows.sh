#!/bin/zsh
# 부하 시연 녹화용 창 배치(macOS). 주소창 없는 Chrome 앱 창 4개를 한 화면에 나란히 띄운다.
#   왼쪽: 고객 메뉴(품절 표시) · 가운데: 사업자 보드 · 오른쪽 위: 운영자 실시간 현황 · 오른쪽 아래: CloudWatch 대시보드
#
# 사용:
#   DEMO_SITE=https://<배포 주소> DEMO_TRUCK=truck-demo DEMO_CLOUDWATCH_URL='<대시보드 주소>' scripts/demo-windows.sh
#   scripts/demo-windows.sh            # 값이 없으면 로컬 모의 모드(http://localhost:5173, truck-01)
#   DEMO_X=0 DEMO_Y=0 DEMO_W=1728 DEMO_H=1117 scripts/demo-windows.sh   # 배치할 화면 영역(기본: 왼쪽 보조 모니터 2560x1440)
#
# 왜 프로필을 나누나: 로그인 토큰이 사이트별 localStorage에 있어서, 같은 프로필이면 사업자와 운영자가 한 계정으로 섞인다.
# 역할마다 별도 --user-data-dir(별도 Chrome 인스턴스)을 쓰고, 로그인은 처음 한 번만 하면 그 폴더에 남는다.
# 이 창들은 Claude 브라우저 확장이 조작하지 않으므로 "작업 중" 표시도 녹화에 찍히지 않는다.
# 모의 모드는 반대로, 탭 사이 상태 공유가 localStorage라서 모든 창을 한 프로필에 띄운다(모의 로그인은 창마다 따로).
#
# 배포 주소와 대시보드 주소는 저장소에 올리지 않는다. 환경 변수로만 넘긴다.

SITE=${DEMO_SITE:-http://localhost:5173}
TRUCK=${DEMO_TRUCK:-}
CW=${DEMO_CLOUDWATCH_URL:-}
X=${DEMO_X:--2560}
Y=${DEMO_Y:-0}
W=${DEMO_W:-2560}
H=${DEMO_H:-1440}
BASE=${DEMO_PROFILE_DIR:-$HOME/.config/foodtruck/chrome-demo}
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

if [[ $SITE == *localhost* || $SITE == *127.0.0.1* ]]; then
  MOCK=1
  TRUCK=${TRUCK:-truck-01}
else
  MOCK=0
  TRUCK=${TRUCK:-truck-demo}
fi

TOP=$((Y + 30))           # 메뉴 막대 아래
AH=$((H - 40))            # 쓸 수 있는 높이
CUST_W=430
RIGHT_W=$(((W - CUST_W) / 2))
OWNER_W=$((W - CUST_W - RIGHT_W))
LIVE_H=$((AH * 58 / 100))

win() { # 프로필 주소 x y w h
  mkdir -p "$BASE/$1"
  "$CHROME" --user-data-dir="$BASE/$1" --no-first-run --no-default-browser-check \
    --app="$2" --window-position="$3,$4" --window-size="$5,$6" >/dev/null 2>&1 &
  sleep 2
  # 이미 떠 있는 인스턴스에 창을 더하면 위치·크기 인자를 무시하므로, 방금 앞에 뜬 창을 System Events로 옮긴다.
  # (터미널 앱에 손쉬운 사용 권한이 없으면 이 단계만 실패하고 창은 그대로 뜬다)
  local pid=$(pgrep -o -f "MacOS/Google Chrome --user-data-dir=$BASE/$1 ")
  [[ -z $pid ]] && return
  osascript -e "tell application \"System Events\" to tell (first process whose unix id is $pid)
    set frontmost to true
    set position of window 1 to {$3, $4}
    set size of window 1 to {$5, $6}
  end tell" >/dev/null 2>&1 || echo "창 위치를 못 옮겼습니다(손쉬운 사용 권한 확인)."
}

p() { [[ $MOCK == 1 ]] && echo mock || echo "$1"; }

win "$(p customer)" "$SITE/t/$TRUCK" "$X" "$TOP" "$CUST_W" "$AH"
win "$(p owner)" "$SITE/owner" $((X + CUST_W)) "$TOP" "$OWNER_W" "$AH"
win "$(p admin)" "$SITE/admin/live" $((X + CUST_W + OWNER_W)) "$TOP" "$RIGHT_W" "$LIVE_H"
if [[ -n $CW ]]; then
  win "$(p aws)" "$CW" $((X + CUST_W + OWNER_W)) $((TOP + LIVE_H)) "$RIGHT_W" $((AH - LIVE_H))
fi

echo "창을 띄웠습니다($([[ $MOCK == 1 ]] && echo 모의 || echo 실제) 모드, 트럭 $TRUCK)."
echo "처음이면 사업자 창은 $TRUCK 사업자 계정, 운영자 창은 운영자 계정으로 로그인하세요$([[ -n $CW ]] && echo ', CloudWatch 창은 AWS 콘솔 로그인')."
