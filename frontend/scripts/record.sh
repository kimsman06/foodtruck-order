#!/bin/zsh
# 화면 하나를 그대로 녹화한다(macOS screencapture, 레티나 해상도 .mov, 소리 없음).
# 사용: scripts/record.sh <저장 경로.mov> [화면 번호(기본 2: 보조 모니터)] [최대 초(기본 900)]
# 끝낼 때는 Ctrl+C(또는 이 프로세스에 SIGINT). 처음 실행하면 macOS가 터미널의 화면 기록 권한을 물을 수 있다.
OUT=${1:?저장할 .mov 경로를 주세요}
DISPLAY_NO=${2:-2}
MAX=${3:-900}
mkdir -p "$(dirname "$OUT")"
echo "녹화 시작: 화면 $DISPLAY_NO → $OUT (최대 ${MAX}초, Ctrl+C로 종료)"
exec screencapture -x -v -D"$DISPLAY_NO" -V"$MAX" "$OUT"
