// 실시간 알림 클라이언트. 실제 모드는 API Gateway WebSocket(wss://...?token=<idToken>),
// 모의 모드는 mockServer의 이벤트를 받는다. 끊기면 지수 백오프로 다시 연결하고,
// 다시 연결되면 onReconnect 구독자가 REST로 현재 상태를 한 번 더 읽는다.
import { auth, type AuthUser } from './auth'
import { getConfig, isMock } from './config'
import { mockServer } from './mock/mockServer'
import type { WsMessage } from './types'

export type ConnectionState = 'idle' | 'connecting' | 'open' | 'reconnecting'

type MessageFn = (msg: WsMessage) => void
type VoidFn = () => void
type StateFn = (s: ConnectionState) => void

const BASE_DELAY_MS = 1000
const MAX_DELAY_MS = 30000

class RealtimeClient {
  private socket: WebSocket | null = null
  private messageFns = new Set<MessageFn>()
  private reconnectFns = new Set<VoidFn>()
  private stateFns = new Set<StateFn>()
  private attempt = 0
  private timer: ReturnType<typeof setTimeout> | null = null
  private running = false
  private everOpened = false
  private mockUnsub: VoidFn | null = null
  state: ConnectionState = 'idle'

  /** 로그인한 사용자로 연결을 시작한다. 이미 연결돼 있으면 다시 붙는다. */
  start(user: AuthUser) {
    this.stop()
    this.running = true
    this.everOpened = false
    if (isMock()) {
      this.mockUnsub = mockServer().subscribe((msg) => {
        if (this.isForUser(msg, user)) this.dispatch(msg)
      })
      this.setState('open')
      return
    }
    void this.connect()
  }

  stop() {
    this.running = false
    if (this.timer) clearTimeout(this.timer)
    this.timer = null
    this.mockUnsub?.()
    this.mockUnsub = null
    if (this.socket) {
      this.socket.onclose = null
      this.socket.close()
      this.socket = null
    }
    this.attempt = 0
    this.setState('idle')
  }

  onMessage(fn: MessageFn): VoidFn {
    this.messageFns.add(fn)
    return () => this.messageFns.delete(fn)
  }

  onReconnect(fn: VoidFn): VoidFn {
    this.reconnectFns.add(fn)
    return () => this.reconnectFns.delete(fn)
  }

  onStateChange(fn: StateFn): VoidFn {
    this.stateFns.add(fn)
    return () => this.stateFns.delete(fn)
  }

  // 서버는 고객에게는 자기 주문만, 사업자에게는 자기 트럭 것만 보낸다. 모의 모드에서 같은 필터를 흉내 낸다.
  private isForUser(msg: WsMessage, user: AuthUser): boolean {
    const truckId = msg.type === 'NEW_ORDER' ? msg.order.truckId : msg.truckId
    if (user.groups.includes('owners')) return truckId === user.truckId
    if (msg.type === 'NEW_ORDER') return false
    return true // 모의 모드의 고객: 화면이 자기 orderId만 골라 쓴다.
  }

  private setState(s: ConnectionState) {
    this.state = s
    for (const fn of this.stateFns) fn(s)
  }

  private dispatch(msg: WsMessage) {
    for (const fn of this.messageFns) fn(msg)
  }

  private async connect() {
    const base = getConfig().wsUrl
    if (!base) return
    this.setState(this.everOpened ? 'reconnecting' : 'connecting')
    // 재연결 때마다 새 토큰을 받는다(ID 토큰은 1시간이면 만료).
    const token = await auth().getIdToken()
    if (!this.running) return
    if (!token) {
      // 세션 갱신이 잠깐 실패해도 연결을 영영 포기하지 않는다. 로그아웃이면 stop()이 running을 끈다.
      this.scheduleReconnect()
      return
    }
    const sep = base.includes('?') ? '&' : '?'
    const ws = new WebSocket(`${base}${sep}token=${encodeURIComponent(token)}`)
    this.socket = ws

    ws.onopen = () => {
      const isReconnect = this.everOpened
      this.everOpened = true
      this.attempt = 0
      this.setState('open')
      if (isReconnect) for (const fn of this.reconnectFns) fn()
    }
    ws.onmessage = (e) => {
      try {
        this.dispatch(JSON.parse(String(e.data)) as WsMessage)
      } catch {
        console.warn('[ws] 해석할 수 없는 메시지', e.data)
      }
    }
    ws.onclose = () => {
      this.socket = null
      if (!this.running) return
      this.everOpened = true // 처음 연결이 실패한 경우도 다음 성공 때 상태를 다시 읽게 한다.
      this.scheduleReconnect()
    }
    ws.onerror = () => ws.close()
  }

  /** 재연결 대기 중이면 즉시 다시 시도한다. */
  reconnectNow() {
    if (!this.running || this.state !== 'reconnecting') return
    if (this.timer) clearTimeout(this.timer)
    this.timer = null
    this.attempt = 0
    void this.connect()
  }

  private scheduleReconnect() {
    this.setState('reconnecting')
    const exp = Math.min(MAX_DELAY_MS, BASE_DELAY_MS * 2 ** this.attempt)
    const delay = exp / 2 + Math.random() * (exp / 2) // 지터
    this.attempt += 1
    this.timer = setTimeout(() => void this.connect(), delay)
  }
}

export const realtime = new RealtimeClient()

// 네트워크가 돌아오거나 탭이 다시 보이면 백오프를 기다리지 않고 바로 다시 붙는다.
if (typeof window !== 'undefined') {
  window.addEventListener('online', () => realtime.reconnectNow())
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') realtime.reconnectNow()
  })
}
