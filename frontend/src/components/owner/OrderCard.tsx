// 사업자 보드의 주문 카드 한 장. 주문이 많을 때는 한두 줄짜리 작은 카드(compact)로 보여 준다.
import { memo } from 'react'
import { Spinner } from '../ui'
import { timeText, won, toMs } from '../../lib/format'
import type { Order, OrderStatus } from '../../types'
import { NEXT_ACTION, type NextStatus } from './orderActions'

const ACCENT: Partial<Record<OrderStatus, string>> = {
  CONFIRMED: 'border-sky-400',
  COOKING: 'border-orange-400',
  READY: 'border-emerald-500',
}

function elapsedText(t: number | string, now: number): string {
  const min = Math.floor((now - toMs(t)) / 60000)
  if (!Number.isFinite(min) || min < 1) return '방금'
  if (min < 60) return `${min}분 경과`
  return `${Math.floor(min / 60)}시간 ${min % 60}분 경과`
}

/** "국물 떡볶이×2 외 1" 처럼 첫 메뉴와 나머지 개수 */
function itemsSummary(order: Order): string {
  const [first, ...rest] = order.items
  if (!first) return order.orderName ?? '–'
  return `${first.name}×${first.qty}${rest.length ? ` 외 ${rest.length}` : ''}`
}

interface Props {
  order: Order
  now: number
  flash: boolean
  pending: boolean
  error?: string
  onAdvance: (order: Order, next: NextStatus) => void
  onDismissError: (orderId: string) => void
  compact?: boolean
}

function ErrorLine({ error, onDismiss }: { error: string; onDismiss: () => void }) {
  return (
    <div role="alert" className="mt-2 flex items-start justify-between gap-2 rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-800 ring-1 ring-rose-200">
      <span>{error}</span>
      <button type="button" className="shrink-0 font-bold" aria-label="오류 닫기" onClick={onDismiss}>
        ✕
      </button>
    </div>
  )
}

// 주문이 들어올 때마다 보드 전체가 다시 그려지므로, 바뀐 카드만 다시 그리도록 memo 한다.
export const OrderCard = memo(function OrderCard({ order, now, flash, pending, error, onAdvance, onDismissError, compact }: Props) {
  const action = NEXT_ACTION[order.status]
  const late = now - toMs(order.createdAt) > 15 * 60000
  if (compact) {
    return (
      <article
        className={`rounded-xl border-l-[6px] bg-white px-3 py-2 shadow-sm ring-1 ring-stone-200 ${ACCENT[order.status] ?? 'border-stone-300'} ${flash ? 'animate-flash-new' : ''}`}
      >
        <div className="flex items-center gap-3">
          <p className="w-16 shrink-0 text-3xl leading-none font-black tracking-tight text-stone-900 tabular-nums">{order.pickupNumber ?? '–'}</p>
          <div className="min-w-0 flex-1">
            <p className="truncate text-base font-bold text-stone-800" title={order.items.map((it) => `${it.name}×${it.qty}`).join(', ')}>
              {itemsSummary(order)}
            </p>
            <p className={`text-xs font-semibold ${late ? 'text-rose-600' : 'text-stone-400'}`}>
              {flash && <span className="mr-1 rounded-full bg-festa-pink px-1.5 py-px font-bold text-white">NEW</span>}
              {elapsedText(order.createdAt, now)}
            </p>
          </div>
          {action && (
            <button
              type="button"
              disabled={pending}
              onClick={() => onAdvance(order, action.next)}
              className={`inline-flex min-h-12 w-24 shrink-0 items-center justify-center gap-1 rounded-lg px-2 text-base font-bold text-white transition disabled:cursor-wait ${action.className}`}
            >
              {pending ? <Spinner small /> : action.label}
            </button>
          )}
        </div>
        {error && <ErrorLine error={error} onDismiss={() => onDismissError(order.orderId)} />}
      </article>
    )
  }
  return (
    <article
      className={`rounded-2xl border-l-8 bg-white p-4 shadow-sm ring-1 ring-stone-200 ${ACCENT[order.status] ?? 'border-stone-300'} ${flash ? 'animate-flash-new' : ''}`}
    >
      <header className="flex items-start justify-between gap-2">
        <div>
          <p className="text-xs font-semibold text-stone-500">픽업 번호</p>
          <p className="text-4xl leading-none font-black tracking-tight text-stone-900 tabular-nums">{order.pickupNumber ?? '–'}</p>
        </div>
        <div className="text-right">
          <p className="text-base font-bold text-stone-700 tabular-nums">{timeText(order.createdAt)}</p>
          <p className={`text-xs font-semibold ${late ? 'text-rose-600' : 'text-stone-400'}`}>{elapsedText(order.createdAt, now)}</p>
          {flash && <span className="mt-1 inline-block rounded-full bg-festa-pink px-2 py-0.5 text-xs font-bold text-white">NEW</span>}
        </div>
      </header>

      <ul className="mt-3 space-y-1 border-t border-dashed border-stone-200 pt-3">
        {order.items.map((it, i) => (
          <li key={`${it.menuId}-${i}`} className="flex items-baseline justify-between gap-2 text-lg font-semibold text-stone-800">
            <span className="min-w-0 break-words">{it.name}</span>
            <span className="shrink-0 text-xl font-black text-brand-600 tabular-nums">× {it.qty}</span>
          </li>
        ))}
      </ul>

      <p className="mt-2 text-right text-sm font-semibold text-stone-500 tabular-nums">{won(order.totalAmount)}</p>

      {error && <ErrorLine error={error} onDismiss={() => onDismissError(order.orderId)} />}

      {action && (
        <button
          type="button"
          disabled={pending}
          onClick={() => onAdvance(order, action.next)}
          className={`mt-3 inline-flex min-h-14 w-full items-center justify-center gap-2 rounded-xl px-4 text-lg font-bold text-white transition disabled:cursor-wait ${action.className}`}
        >
          {pending && <Spinner small />}
          {pending ? '처리 중…' : action.label}
        </button>
      )}
    </article>
  )
})
