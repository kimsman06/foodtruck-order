// /owner 실시간 주문 보드: 새 주문(CONFIRMED) → 조리 중(COOKING) → 픽업 대기(READY).
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useAuth } from '../../AuthContext'
import { ApiError, api, mockControls } from '../../api'
import { CompactToggle, ConnectionBadge, RecentOrdersCounter, SoundToggle } from '../../components/owner/BoardControls'
import { useChime } from '../../components/owner/chime'
import { useCompactCards } from '../../components/owner/compactPref'
import { mergeReloaded } from '../../components/owner/mergeOrders'
import { NewOrderPill, type PillState } from '../../components/owner/NewOrderPill'
import { OrderCard } from '../../components/owner/OrderCard'
import type { NextStatus } from '../../components/owner/orderActions'
import { Button, EmptyState, ErrorBox, MockPanel, PageLoading, PageTitle } from '../../components/ui'
import { isMock } from '../../config'
import { useConnectionState, useOnReconnect, useRealtime } from '../../hooks'
import { won, toMs } from '../../lib/format'
import type { Order, OrderStatus, WsMessage } from '../../types'

type BoardStatus = 'CONFIRMED' | 'COOKING' | 'READY'

const COLUMNS: { status: BoardStatus; title: string; icon: string; head: string; empty: string }[] = [
  { status: 'CONFIRMED', title: '새 주문', icon: '🔔', head: 'bg-sky-100 text-sky-900', empty: '새 주문을 기다리는 중입니다.' },
  { status: 'COOKING', title: '조리 중', icon: '🔥', head: 'bg-orange-100 text-orange-900', empty: '조리 중인 주문이 없습니다.' },
  { status: 'READY', title: '픽업 대기', icon: '🛎️', head: 'bg-emerald-100 text-emerald-900', empty: '픽업을 기다리는 주문이 없습니다.' },
]

const BOARD_STATUSES: OrderStatus[] = ['CONFIRMED', 'COOKING', 'READY']
const FLASH_MS = 6000
/** 새 주문 1건 알림은 예전처럼 잠시 뒤 사라진다. 2건 이상 모이면 사장님이 누를 때까지 둔다. */
const BANNER_MS = 6000
/** 처음 보는 주문의 ORDER_STATUS가 오면 NEW_ORDER가 뒤따를 수 있으므로 잠깐 기다렸다가 목록을 다시 읽는다. */
const UNKNOWN_RELOAD_DELAY_MS = 1500
/** 모르는 주문 때문에 다시 읽는 것은 이 간격보다 자주 하지 않는다(부하 때 GET 폭주 방지). */
const UNKNOWN_RELOAD_GAP_MS = 3000
/** 한 열에 처음 그리는 카드 수, "더 보기" 한 번에 늘어나는 수 */
const PAGE = 30
const RECENT_WINDOW_MS = 60000
const RECENT_TICK_MS = 2000

const time = (o: Order) => toMs(o.createdAt)

function isToday(t: number | string): boolean {
  const d = new Date(toMs(t))
  const n = new Date()
  return d.getFullYear() === n.getFullYear() && d.getMonth() === n.getMonth() && d.getDate() === n.getDate()
}

function pruneFlash(m: Map<string, number>, t: number): Map<string, number> {
  let changed = false
  const next = new Map<string, number>()
  for (const [id, until] of m) {
    if (until > t) next.set(id, until)
    else changed = true
  }
  return changed ? next : m
}

function without<T>(rec: Record<string, T>, key: string): Record<string, T> {
  if (!(key in rec)) return rec
  const next = { ...rec }
  delete next[key]
  return next
}

export default function OwnerBoard() {
  const { user } = useAuth()
  const truckId = user?.truckId ?? null
  if (!truckId) {
    return (
      <EmptyState icon="🚚" title="트럭이 연결되지 않은 사업자 계정입니다.">
        운영자에게 계정의 트럭 연결(custom:truckId)을 요청해 주세요.
      </EmptyState>
    )
  }
  return <Board truckId={truckId} />
}

function Board({ truckId }: { truckId: string }) {
  const conn = useConnectionState()
  const chime = useChime()

  const [orders, setOrders] = useState<Order[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [refreshError, setRefreshError] = useState<string | null>(null)
  const [pending, setPending] = useState<Record<string, true>>({})
  const [errors, setErrors] = useState<Record<string, string>>({})
  // 주문 ID → 깜빡임이 끝나는 시각. 타이머 하나가 1초마다 지난 것을 치운다.
  const [flash, setFlash] = useState<Map<string, number>>(() => new Map())
  const [pill, setPill] = useState<PillState | null>(null)
  const [recent, setRecent] = useState(0)
  const [limits, setLimits] = useState<Record<BoardStatus, number>>({ CONFIRMED: PAGE, COOKING: PAGE, READY: PAGE })
  const [tab, setTab] = useState<BoardStatus>('CONFIRMED')
  const [now, setNow] = useState(() => Date.now())

  const ordersRef = useRef(orders)
  useEffect(() => {
    ordersRef.current = orders
  }, [orders])
  const pendingRef = useRef(pending)
  useEffect(() => {
    pendingRef.current = pending
  }, [pending])
  const announced = useRef(new Set<string>())
  /** 주문 ID → 화면에서 마지막으로 바뀐 시각. 다시 읽은 목록과 합칠 때 쓴다. */
  const touched = useRef(new Map<string, number>())
  const arrivals = useRef<number[]>([])
  const pillCount = useRef(0)
  const pillTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const unknownTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const unknownIds = useRef(new Set<string>())
  const lastReloadAt = useRef(0)
  const loadSeq = useRef(0)
  const initialized = useRef(false)
  const announceRef = useRef<(list: Order[]) => void>(() => {})
  const boardTop = useRef<HTMLDivElement>(null)

  const touch = (id: string) => touched.current.set(id, Date.now())

  const countRecent = useCallback((t: number) => {
    const a = arrivals.current
    let i = 0
    while (i < a.length && a[i] <= t - RECENT_WINDOW_MS) i++
    if (i) a.splice(0, i)
    return a.length
  }, [])

  useEffect(() => {
    const tick = setInterval(() => setNow(Date.now()), 30000)
    const recentTick = setInterval(() => setRecent(countRecent(Date.now())), RECENT_TICK_MS)
    return () => {
      clearInterval(tick)
      clearInterval(recentTick)
      if (pillTimer.current) clearTimeout(pillTimer.current)
      if (unknownTimer.current) clearTimeout(unknownTimer.current)
    }
  }, [countRecent])

  // 깜빡이는 카드가 있을 때만 도는 타이머 하나(주문마다 타이머를 만들지 않는다).
  const flashing = flash.size > 0
  useEffect(() => {
    if (!flashing) return
    const t = setInterval(() => setFlash((m) => pruneFlash(m, Date.now())), 1000)
    return () => clearInterval(t)
  }, [flashing])

  const reload = useCallback(async () => {
    const seq = ++loadSeq.current
    const startedAt = Date.now()
    lastReloadAt.current = startedAt
    try {
      const list = await api.listOwnerOrders()
      if (seq !== loadSeq.current) return
      // 처음 읽을 때가 아니면, NEW_ORDER를 놓쳐 목록에서 처음 보게 된 새 주문도 알린다.
      const missed = initialized.current ? list.filter((o) => o.status === 'CONFIRMED' && !announced.current.has(o.orderId)) : []
      for (const o of list) announced.current.add(o.orderId)
      initialized.current = true
      const snapshot = new Map(touched.current)
      setOrders((cur) => mergeReloaded(cur, list, snapshot, startedAt))
      // 이번 읽기보다 먼저 바뀐 기록은 더 필요 없다.
      for (const [id, t] of touched.current) if (t < startedAt) touched.current.delete(id)
      announceRef.current(missed)
      setLoadError(null)
      setRefreshError(null)
    } catch (err) {
      if (seq !== loadSeq.current) return
      const msg = err instanceof Error ? err.message : '주문을 불러오지 못했습니다.'
      // 이미 보드가 떠 있으면 화면은 두고 위에 알림만 띄운다.
      if (ordersRef.current.length) setRefreshError(msg)
      else setLoadError(msg)
    } finally {
      if (seq === loadSeq.current) setLoading(false)
    }
  }, [])

  useEffect(() => {
    void reload()
  }, [reload])

  useOnReconnect(() => void reload())

  // 모르는 주문의 상태 알림이 쏟아져도 대기 중인 타이머는 하나, 다시 읽기는 3초에 한 번까지만.
  const scheduleUnknownReload = useCallback(
    (id: string) => {
      unknownIds.current.add(id)
      if (unknownTimer.current) return
      const fire = () => {
        const wait = lastReloadAt.current + UNKNOWN_RELOAD_GAP_MS - Date.now()
        if (wait > 0) {
          unknownTimer.current = setTimeout(fire, wait)
          return
        }
        unknownTimer.current = null
        const ids = unknownIds.current
        unknownIds.current = new Set()
        if ([...ids].some((x) => !announced.current.has(x))) void reload()
      }
      unknownTimer.current = setTimeout(fire, UNKNOWN_RELOAD_DELAY_MS)
    },
    [reload],
  )

  const dismissPill = useCallback(() => {
    pillCount.current = 0
    if (pillTimer.current) clearTimeout(pillTimer.current)
    pillTimer.current = null
    setPill(null)
  }, [])

  const announce = useCallback(
    (list: Order[]) => {
      if (!list.length) return
      const t = Date.now()
      setFlash((m) => {
        const n = new Map(m)
        for (const o of list) n.set(o.orderId, t + FLASH_MS)
        return n
      })
      for (let i = 0; i < list.length; i++) arrivals.current.push(t)
      setRecent(countRecent(t))
      const latest = list.reduce((a, b) => (time(b) > time(a) ? b : a))
      pillCount.current += list.length
      setPill({ count: pillCount.current, pickupNumber: latest.pickupNumber })
      if (pillTimer.current) clearTimeout(pillTimer.current)
      pillTimer.current = pillCount.current === 1 ? setTimeout(dismissPill, BANNER_MS) : null
      chime.notify()
    },
    [chime, countRecent, dismissPill],
  )

  useEffect(() => {
    announceRef.current = announce
  }, [announce])

  useRealtime((msg: WsMessage) => {
    if (msg.type === 'NEW_ORDER') {
      const order = msg.order
      if (order.truckId !== truckId) return
      touch(order.orderId)
      setOrders((list) =>
        list.some((o) => o.orderId === order.orderId)
          ? list.map((o) => (o.orderId === order.orderId ? { ...o, ...order } : o))
          : [order, ...list],
      )
      if (!announced.current.has(order.orderId)) {
        announced.current.add(order.orderId)
        announce([order])
      }
      return
    }
    if (msg.type !== 'ORDER_STATUS' || msg.truckId !== truckId) return

    // ordersRef는 렌더 뒤에 갱신되므로, 같은 순간에 온 NEW_ORDER도 알도록 announced로 판단한다.
    const known = announced.current.has(msg.orderId) || ordersRef.current.some((o) => o.orderId === msg.orderId)
    if (!known) {
      if (BOARD_STATUSES.includes(msg.status)) scheduleUnknownReload(msg.orderId)
      return
    }
    touch(msg.orderId)
    if (msg.status === 'CANCELLED') {
      setOrders((list) => list.filter((o) => o.orderId !== msg.orderId))
      return
    }
    setOrders((list) =>
      list.some((o) => o.orderId === msg.orderId)
        ? list.map((o) =>
            o.orderId === msg.orderId ? { ...o, status: msg.status, pickupNumber: msg.pickupNumber ?? o.pickupNumber } : o,
          )
        : list,
    )
  })

  // 카드 memo가 듣도록 pending은 ref로 읽어 함수가 바뀌지 않게 한다.
  const advance = useCallback(
    async (order: Order, next: NextStatus) => {
      const id = order.orderId
      if (pendingRef.current[id]) return
      const prev = order.status
      pendingRef.current = { ...pendingRef.current, [id]: true }
      setPending((p) => ({ ...p, [id]: true }))
      setErrors((e) => without(e, id))
      setFlash((m) => {
        if (!m.has(id)) return m
        const n = new Map(m)
        n.delete(id)
        return n
      })
      // 낙관적으로 먼저 옮기고, 실패하면 되돌린다.
      touch(id)
      setOrders((list) => list.map((o) => (o.orderId === id ? { ...o, status: next } : o)))
      try {
        const res = await api.updateOrderStatus(id, next)
        touch(id)
        setOrders((list) => list.map((o) => (o.orderId === id ? { ...o, status: res.status } : o)))
      } catch (err) {
        touch(id)
        setOrders((list) => list.map((o) => (o.orderId === id && o.status === next ? { ...o, status: prev } : o)))
        setErrors((e) => ({ ...e, [id]: err instanceof Error ? err.message : '상태를 바꾸지 못했습니다.' }))
        // 상태가 이미 바뀐 경우(다른 기기에서 처리 등) 서버 기준으로 다시 맞춘다.
        if (err instanceof ApiError && err.status === 409) void reload()
      } finally {
        pendingRef.current = without(pendingRef.current, id)
        setPending((p) => without(p, id))
      }
    },
    [reload],
  )

  const dismissError = useCallback((id: string) => setErrors((e) => without(e, id)), [])

  const columns = useMemo(() => {
    const by: Record<BoardStatus, Order[]> = { CONFIRMED: [], COOKING: [], READY: [] }
    for (const o of orders) if (o.status in by) by[o.status as BoardStatus].push(o)
    by.CONFIRMED.sort((a, b) => time(b) - time(a)) // 새 주문은 최신이 위
    by.COOKING.sort((a, b) => time(a) - time(b)) // 오래 기다린 주문이 위
    by.READY.sort((a, b) => time(a) - time(b))
    return by
  }, [orders])

  const activeCount = columns.CONFIRMED.length + columns.COOKING.length + columns.READY.length
  const cards = useCompactCards(activeCount)

  const today = useMemo(() => {
    const done = orders.filter((o) => o.status === 'COMPLETED' && isToday(o.createdAt))
    return { count: done.length, revenue: done.reduce((s, o) => s + o.totalAmount, 0) }
  }, [orders])

  const openPill = () => {
    setTab('CONFIRMED')
    dismissPill()
    boardTop.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  const [simulating, setSimulating] = useState(false)
  const simulate = () => {
    setSimulating(true)
    try {
      mockControls.simulateIncomingOrder(truckId)
    } finally {
      setTimeout(() => setSimulating(false), 300)
    }
  }
  const stopRush = useRef<(() => void) | null>(null)
  const [rushing, setRushing] = useState(false)
  // 보드를 떠나면 모의 몰려오기도 멈춘다.
  useEffect(() => () => stopRush.current?.(), [])
  const toggleRush = () => {
    if (stopRush.current) {
      stopRush.current()
      stopRush.current = null
      setRushing(false)
      return
    }
    const durationMs = 60000
    stopRush.current = mockControls.simulateRush(truckId, 200, durationMs)
    setRushing(true)
    setTimeout(() => {
      stopRush.current = null
      setRushing(false)
    }, durationMs)
  }

  return (
    <div>
      <NewOrderPill pill={pill} onOpen={openPill} onDismiss={dismissPill} />

      <PageTitle sub="결제가 끝난 주문이 실시간으로 들어옵니다.">주문 보드</PageTitle>

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <ConnectionBadge state={conn} />
        <SoundToggle enabled={chime.enabled} onToggle={chime.toggle} supported={chime.supported} />
        <CompactToggle compact={cards.compact} isAuto={cards.isAuto} onToggle={cards.toggle} />
        <RecentOrdersCounter count={recent} />
        <span className="ml-auto rounded-full bg-white px-3 py-1.5 text-sm font-semibold text-stone-600 ring-1 ring-stone-200">
          오늘 픽업 완료 <b className="text-stone-900 tabular-nums">{today.count}</b>건 · <span className="tabular-nums">{won(today.revenue)}</span>
        </span>
      </div>

      {refreshError && (
        <div className="mb-3">
          <ErrorBox message={`최신 주문을 다시 읽지 못했습니다: ${refreshError}`} onRetry={() => void reload()} />
        </div>
      )}

      <div ref={boardTop} className="scroll-mt-24" />
      {loading ? (
        <PageLoading />
      ) : loadError ? (
        <ErrorBox
          message={loadError}
          onRetry={() => {
            setLoading(true)
            setLoadError(null)
            void reload()
          }}
        />
      ) : (
        <>
          {/* 모바일: 탭 */}
          <div className="mb-3 grid grid-cols-3 gap-1 rounded-2xl bg-white p-1 ring-1 ring-stone-200 md:hidden" role="tablist">
            {COLUMNS.map((c) => {
              const active = tab === c.status
              const n = columns[c.status].length
              return (
                <button
                  key={c.status}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => setTab(c.status)}
                  className={`flex min-h-12 items-center justify-center gap-1.5 rounded-xl px-1 text-base font-bold transition ${active ? 'bg-brand-500 text-white shadow' : 'text-stone-600'}`}
                >
                  {c.title}
                  <span
                    className={`min-w-6 rounded-full px-1.5 text-sm tabular-nums ${active ? 'bg-white/25' : n && c.status === 'CONFIRMED' ? 'bg-festa-pink text-white' : 'bg-stone-100'}`}
                  >
                    {n}
                  </span>
                </button>
              )
            })}
          </div>

          {/* 넓은 화면: 3열 */}
          <div className="grid gap-4 md:grid-cols-3 md:gap-3">
            {COLUMNS.map((c) => {
              const list = columns[c.status]
              // 주문이 수백 건이어도 열마다 앞의 일부만 그린다(머리의 숫자는 전체).
              const limit = limits[c.status]
              const shown = list.length > limit ? list.slice(0, limit) : list
              const rest = list.length - shown.length
              return (
                <section key={c.status} className={tab === c.status ? 'block' : 'hidden md:block'} aria-label={c.title}>
                  <h2 className={`mb-3 hidden items-center justify-between rounded-xl px-3 py-2 text-lg font-extrabold md:flex ${c.head}`}>
                    <span>
                      <span aria-hidden>{c.icon}</span> {c.title}
                    </span>
                    <span className="rounded-full bg-white/80 px-2.5 text-base tabular-nums">{list.length}</span>
                  </h2>
                  {list.length === 0 ? (
                    <p className="rounded-2xl border-2 border-dashed border-stone-200 py-10 text-center text-stone-400">{c.empty}</p>
                  ) : (
                    <div className={cards.compact ? 'space-y-2' : 'space-y-3'}>
                      {shown.map((o) => (
                        <OrderCard
                          key={o.orderId}
                          order={o}
                          now={now}
                          flash={flash.has(o.orderId)}
                          pending={!!pending[o.orderId]}
                          error={errors[o.orderId]}
                          onAdvance={advance}
                          onDismissError={dismissError}
                          compact={cards.compact}
                        />
                      ))}
                      {(rest > 0 || limit > PAGE) && (
                        <div className="flex gap-2">
                          {rest > 0 && (
                            <button
                              type="button"
                              onClick={() => setLimits((l) => ({ ...l, [c.status]: l[c.status] + PAGE }))}
                              className="min-h-12 flex-1 rounded-xl bg-white text-base font-bold text-stone-700 ring-1 ring-stone-300 hover:bg-stone-50"
                            >
                              외 <span className="tabular-nums">{rest}</span>건 더 보기
                            </button>
                          )}
                          {limit > PAGE && (
                            <button
                              type="button"
                              onClick={() => setLimits((l) => ({ ...l, [c.status]: PAGE }))}
                              className="min-h-12 rounded-xl px-4 text-sm font-semibold text-stone-500 ring-1 ring-stone-200 hover:bg-stone-50"
                            >
                              접기
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  )}
                </section>
              )
            })}
          </div>
        </>
      )}

      {isMock() && (
        <MockPanel>
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" loading={simulating} onClick={simulate}>
              🛒 가상 주문 들어오게 하기
            </Button>
            <Button variant="secondary" onClick={toggleRush}>
              {rushing ? '⏹ 몰려오기 멈추기' : '🚀 1분에 200건 몰려오게 하기'}
            </Button>
          </div>
          <p className="mt-2 text-teal-800">다른 탭에서 고객 화면으로 주문·결제해도 이 보드에 실시간으로 들어옵니다.</p>
        </MockPanel>
      )}
    </div>
  )
}
