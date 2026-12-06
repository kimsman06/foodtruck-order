// /owner 실시간 주문 보드: 새 주문(CONFIRMED) → 조리 중(COOKING) → 픽업 대기(READY).
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useAuth } from '../../AuthContext'
import { ApiError, api, mockControls } from '../../api'
import { ConnectionBadge, SoundToggle } from '../../components/owner/BoardControls'
import { useChime } from '../../components/owner/chime'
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
const BANNER_MS = 6000
/** 처음 보는 주문의 ORDER_STATUS가 오면 NEW_ORDER가 뒤따를 수 있으므로 잠깐 기다렸다가 목록을 다시 읽는다. */
const UNKNOWN_RELOAD_DELAY_MS = 1500

interface Banner {
  key: string
  orderId: string
  pickupNumber: Order['pickupNumber']
}

const time = (o: Order) => toMs(o.createdAt)

function isToday(t: number | string): boolean {
  const d = new Date(toMs(t))
  const n = new Date()
  return d.getFullYear() === n.getFullYear() && d.getMonth() === n.getMonth() && d.getDate() === n.getDate()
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
  const [flash, setFlash] = useState<Set<string>>(() => new Set())
  const [banners, setBanners] = useState<Banner[]>([])
  const [tab, setTab] = useState<BoardStatus>('CONFIRMED')
  const [now, setNow] = useState(() => Date.now())

  const ordersRef = useRef(orders)
  useEffect(() => {
    ordersRef.current = orders
  }, [orders])
  const announced = useRef(new Set<string>())
  const timers = useRef(new Set<ReturnType<typeof setTimeout>>())
  const loadSeq = useRef(0)
  const initialized = useRef(false)
  const announceRef = useRef<(o: Order) => void>(() => {})

  const later = useCallback((fn: () => void, ms: number) => {
    const t = setTimeout(() => {
      timers.current.delete(t)
      fn()
    }, ms)
    timers.current.add(t)
  }, [])

  useEffect(() => {
    const set = timers.current
    const tick = setInterval(() => setNow(Date.now()), 30000)
    return () => {
      clearInterval(tick)
      for (const t of set) clearTimeout(t)
      set.clear()
    }
  }, [])

  const reload = useCallback(async () => {
    const seq = ++loadSeq.current
    try {
      const list = await api.listOwnerOrders()
      if (seq !== loadSeq.current) return
      // 처음 읽을 때가 아니면, NEW_ORDER를 놓쳐 목록에서 처음 보게 된 새 주문도 알린다.
      const missed = initialized.current ? list.filter((o) => o.status === 'CONFIRMED' && !announced.current.has(o.orderId)) : []
      for (const o of list) announced.current.add(o.orderId)
      initialized.current = true
      setOrders(list)
      for (const o of missed) announceRef.current(o)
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

  const announce = useCallback(
    (order: Order) => {
      setFlash((s) => new Set(s).add(order.orderId))
      later(() => {
        setFlash((s) => {
          const n = new Set(s)
          n.delete(order.orderId)
          return n
        })
      }, FLASH_MS)
      const key = `${order.orderId}-${Date.now()}`
      setBanners((b) => [{ key, orderId: order.orderId, pickupNumber: order.pickupNumber }, ...b].slice(0, 3))
      later(() => setBanners((b) => b.filter((x) => x.key !== key)), BANNER_MS)
      chime.notify()
    },
    [later, chime],
  )

  useEffect(() => {
    announceRef.current = announce
  }, [announce])

  useRealtime((msg: WsMessage) => {
    if (msg.type === 'NEW_ORDER') {
      const order = msg.order
      if (order.truckId !== truckId) return
      setOrders((list) =>
        list.some((o) => o.orderId === order.orderId)
          ? list.map((o) => (o.orderId === order.orderId ? { ...o, ...order } : o))
          : [order, ...list],
      )
      if (!announced.current.has(order.orderId)) {
        announced.current.add(order.orderId)
        announce(order)
      }
      return
    }
    if (msg.type !== 'ORDER_STATUS' || msg.truckId !== truckId) return

    const known = ordersRef.current.some((o) => o.orderId === msg.orderId)
    if (!known) {
      if (!BOARD_STATUSES.includes(msg.status)) return
      const id = msg.orderId
      later(() => {
        if (!ordersRef.current.some((o) => o.orderId === id)) void reload()
      }, UNKNOWN_RELOAD_DELAY_MS)
      return
    }
    if (msg.status === 'CANCELLED') {
      setOrders((list) => list.filter((o) => o.orderId !== msg.orderId))
      return
    }
    setOrders((list) =>
      list.map((o) =>
        o.orderId === msg.orderId ? { ...o, status: msg.status, pickupNumber: msg.pickupNumber ?? o.pickupNumber } : o,
      ),
    )
  })

  const advance = useCallback(
    async (order: Order, next: NextStatus) => {
      const id = order.orderId
      if (pending[id]) return
      const prev = order.status
      setPending((p) => ({ ...p, [id]: true }))
      setErrors((e) => without(e, id))
      setFlash((s) => {
        if (!s.has(id)) return s
        const n = new Set(s)
        n.delete(id)
        return n
      })
      // 낙관적으로 먼저 옮기고, 실패하면 되돌린다.
      setOrders((list) => list.map((o) => (o.orderId === id ? { ...o, status: next } : o)))
      try {
        const res = await api.updateOrderStatus(id, next)
        setOrders((list) => list.map((o) => (o.orderId === id ? { ...o, status: res.status } : o)))
      } catch (err) {
        setOrders((list) => list.map((o) => (o.orderId === id && o.status === next ? { ...o, status: prev } : o)))
        setErrors((e) => ({ ...e, [id]: err instanceof Error ? err.message : '상태를 바꾸지 못했습니다.' }))
        // 상태가 이미 바뀐 경우(다른 기기에서 처리 등) 서버 기준으로 다시 맞춘다.
        if (err instanceof ApiError && err.status === 409) void reload()
      } finally {
        setPending((p) => without(p, id))
      }
    },
    [pending, reload],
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

  const today = useMemo(() => {
    const done = orders.filter((o) => o.status === 'COMPLETED' && isToday(o.createdAt))
    return { count: done.length, revenue: done.reduce((s, o) => s + o.totalAmount, 0) }
  }, [orders])

  const [simulating, setSimulating] = useState(false)
  const simulate = () => {
    setSimulating(true)
    try {
      mockControls.simulateIncomingOrder(truckId)
    } finally {
      setTimeout(() => setSimulating(false), 300)
    }
  }

  return (
    <div>
      {/* 새 주문 알림 배너 */}
      <div className="pointer-events-none fixed inset-x-0 top-20 z-30 flex flex-col items-center gap-2 px-4" aria-live="assertive">
        {banners.map((b) => (
          <button
            key={b.key}
            type="button"
            onClick={() => {
              setTab('CONFIRMED')
              setBanners((list) => list.filter((x) => x.key !== b.key))
            }}
            className="pointer-events-auto flex w-full max-w-md items-center gap-3 rounded-2xl bg-gradient-to-r from-festa-pink to-brand-500 px-5 py-3 text-left text-white shadow-lg ring-2 ring-white"
          >
            <span className="text-3xl" aria-hidden>
              🔔
            </span>
            <span className="text-xl font-black">새 주문 #{b.pickupNumber ?? '–'}</span>
            <span className="ml-auto text-sm font-semibold opacity-90">보기</span>
          </button>
        ))}
      </div>

      <PageTitle sub="결제가 끝난 주문이 실시간으로 들어옵니다.">주문 보드</PageTitle>

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <ConnectionBadge state={conn} />
        <SoundToggle enabled={chime.enabled} onToggle={chime.toggle} supported={chime.supported} />
        <span className="ml-auto rounded-full bg-white px-3 py-1.5 text-sm font-semibold text-stone-600 ring-1 ring-stone-200">
          오늘 픽업 완료 <b className="text-stone-900 tabular-nums">{today.count}</b>건 · <span className="tabular-nums">{won(today.revenue)}</span>
        </span>
      </div>

      {refreshError && (
        <div className="mb-3">
          <ErrorBox message={`최신 주문을 다시 읽지 못했습니다: ${refreshError}`} onRetry={() => void reload()} />
        </div>
      )}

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
                    <div className="space-y-3">
                      {list.map((o) => (
                        <OrderCard
                          key={o.orderId}
                          order={o}
                          now={now}
                          flash={flash.has(o.orderId)}
                          pending={!!pending[o.orderId]}
                          error={errors[o.orderId]}
                          onAdvance={advance}
                          onDismissError={dismissError}
                        />
                      ))}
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
          <Button variant="secondary" loading={simulating} onClick={simulate}>
            🛒 가상 주문 들어오게 하기
          </Button>
          <p className="mt-2 text-teal-800">다른 탭에서 고객 화면으로 주문·결제해도 이 보드에 실시간으로 들어옵니다.</p>
        </MockPanel>
      )}
    </div>
  )
}
