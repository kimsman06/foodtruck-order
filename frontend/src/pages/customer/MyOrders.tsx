// 내 주문. 진행 중과 지난 주문으로 나누고, 실시간으로 상태를 갱신한다.
import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../api'
import { EmptyState, ErrorBox, PageLoading, PageTitle, StatusBadge } from '../../components/ui'
import { useOnReconnect, useRealtime } from '../../hooks'
import { dateTimeText, won, toMs } from '../../lib/format'
import type { Order, OrderStatus } from '../../types'

const DONE: OrderStatus[] = ['COMPLETED', 'CANCELLED']

function summary(o: Order): string {
  if (o.orderName) return o.orderName
  if (!o.items.length) return '주문'
  const total = o.items.reduce((n, i) => n + i.qty, 0)
  return total > o.items[0].qty ? `${o.items[0].name} 외 ${total - o.items[0].qty}건` : o.items[0].name
}

function OrderRow({ o }: { o: Order }) {
  const ready = o.status === 'READY'
  return (
    <li>
      <Link
        to={`/orders/${encodeURIComponent(o.orderId)}`}
        className={`flex min-h-20 items-center gap-3 rounded-2xl bg-white p-4 shadow-sm ring-1 transition active:scale-[0.99] ${
          ready ? 'ring-2 ring-emerald-400' : 'ring-stone-100'
        }`}
      >
        {o.pickupNumber != null && o.status !== 'CANCELLED' ? (
          <div className={`flex h-14 w-14 shrink-0 flex-col items-center justify-center rounded-xl ${ready ? 'bg-emerald-500 text-white' : 'bg-brand-100 text-brand-700'}`}>
            <span className="text-[10px] font-semibold opacity-80">번호</span>
            <span className="text-xl leading-none font-black tabular-nums">{o.pickupNumber}</span>
          </div>
        ) : (
          <div aria-hidden className="flex h-14 w-14 shrink-0 items-center justify-center rounded-xl bg-stone-100 text-2xl">
            {o.status === 'CANCELLED' ? '✖️' : '🧾'}
          </div>
        )}
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <StatusBadge status={o.status} />
            {o.truckName && <span className="truncate text-xs text-stone-500">{o.truckName}</span>}
          </div>
          <p className="mt-1 truncate font-semibold">{summary(o)}</p>
          <p className="text-xs text-stone-500">
            {dateTimeText(o.createdAt)} · {won(o.totalAmount)}
          </p>
        </div>
        <span aria-hidden className="text-xl text-stone-300">
          ›
        </span>
      </Link>
    </li>
  )
}

export default function MyOrders() {
  const [orders, setOrders] = useState<Order[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(() => {
    api
      .listMyOrders()
      .then((list) => {
        setOrders([...list].sort((a, b) => toMs(b.createdAt) - toMs(a.createdAt)))
        setError(null)
      })
      .catch((err: unknown) => setError(err instanceof Error ? err.message : '주문 목록을 불러오지 못했습니다.'))
  }, [])

  useEffect(() => {
    load()
  }, [load])

  useRealtime((m) => {
    if (m.type !== 'ORDER_STATUS') return
    setOrders(
      (list) =>
        list?.map((o) =>
          o.orderId === m.orderId
            ? { ...o, status: m.status, pickupNumber: m.pickupNumber ?? o.pickupNumber, cancelReason: m.cancelReason ?? o.cancelReason }
            : o,
        ) ?? list,
    )
  })
  useOnReconnect(load)

  if (error && !orders) return <ErrorBox message={error} onRetry={load} />
  if (!orders) return <PageLoading />

  const active = orders.filter((o) => !DONE.includes(o.status))
  const past = orders.filter((o) => DONE.includes(o.status))

  return (
    <div>
      <PageTitle>내 주문</PageTitle>
      {orders.length === 0 ? (
        <EmptyState icon="🧾" title="아직 주문이 없어요">
          <Link to="/" className="font-semibold text-brand-600 underline">
            트럭 둘러보기
          </Link>
        </EmptyState>
      ) : (
        <>
          <section>
            <h2 className="mb-2 text-sm font-bold text-stone-500">진행 중 {active.length > 0 && <span className="text-brand-600">{active.length}</span>}</h2>
            {active.length ? (
              <ul className="grid gap-2">
                {active.map((o) => (
                  <OrderRow key={o.orderId} o={o} />
                ))}
              </ul>
            ) : (
              <p className="rounded-xl bg-white/60 p-4 text-center text-sm text-stone-500">진행 중인 주문이 없어요.</p>
            )}
          </section>
          {past.length > 0 && (
            <section className="mt-6">
              <h2 className="mb-2 text-sm font-bold text-stone-500">지난 주문</h2>
              <ul className="grid gap-2 opacity-90">
                {past.map((o) => (
                  <OrderRow key={o.orderId} o={o} />
                ))}
              </ul>
            </section>
          )}
        </>
      )}
      {error && (
        <div className="mt-3">
          <ErrorBox message={error} onRetry={load} />
        </div>
      )}
    </div>
  )
}
