import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { WsMessage } from './types'
import { realtime, type ConnectionState } from './ws'

/** 최신 콜백을 ref에 담아, 구독은 한 번만 하고 호출은 늘 최신 것으로 한다. */
function useLatest<T>(value: T) {
  const ref = useRef(value)
  useLayoutEffect(() => {
    ref.current = value
  })
  return ref
}

/** 실시간 메시지를 받는다. */
export function useRealtime(handler: (msg: WsMessage) => void) {
  const ref = useLatest(handler)
  useEffect(() => realtime.onMessage((m) => ref.current(m)), [ref])
}

/** WebSocket이 다시 연결되면 호출된다. 여기서 REST로 상태를 다시 읽는다. */
export function useOnReconnect(handler: () => void) {
  const ref = useLatest(handler)
  useEffect(() => realtime.onReconnect(() => ref.current()), [ref])
}

export function useConnectionState(): ConnectionState {
  const [s, setS] = useState(realtime.state)
  useEffect(() => realtime.onStateChange(setS), [])
  return s
}
