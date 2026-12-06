#!/bin/zsh
# 화면 하나를 그대로 녹화한다(macOS screencapture, .mov, 소리 없음).
#   scripts/record.sh start <저장 경로.mov> [화면 번호(기본 2: 보조 모니터)]
#   scripts/record.sh stop
# 주의: screencapture -v는 Ctrl+C(SIGINT)로 끝내면 파일을 버린다. 그래서 FIFO로 키 입력을 보내 끝낸다.
CTL=${TMPDIR:-/tmp}/foodtruck-record.ctl
case $1 in
  start)
    OUT=${2:?저장할 .mov 경로를 주세요}
    mkdir -p "$(dirname "$OUT")"
    rm -f "$CTL" && mkfifo "$CTL"
    # 쓰는 쪽을 열어 둔 채 잠자는 프로세스. 이게 없으면 screencapture가 바로 입력 끝(EOF)을 받고 멈춘다.
    nohup sleep 86400 > "$CTL" 2>/dev/null &
    echo $! > "$CTL.pid"
    screencapture -x -v -D"${3:-2}" "$OUT" < "$CTL" >/dev/null 2>&1 &
    echo "녹화 중: $OUT (끝낼 때: $0 stop)"
    ;;
  stop)
    [ -p "$CTL" ] || { echo "녹화 중이 아닙니다."; exit 1; }
    echo q > "$CTL"
    sleep 1
    kill "$(cat "$CTL.pid")" 2>/dev/null
    rm -f "$CTL" "$CTL.pid"
    sleep 3
    echo "녹화를 끝냈습니다."
    ;;
  *) echo "사용: $0 start <파일.mov> [화면 번호] | $0 stop"; exit 1 ;;
esac
