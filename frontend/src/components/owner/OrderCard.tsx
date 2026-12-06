// 사업자 보드의 주문 카드 한 장.
import { Spinner } from '../ui'
import { timeText, won } from '../../lib/format'
import type { Order, OrderStatus } from '../../types'
import { NEXT_ACTION, type NextStatus } from './orderActions'

const ACCENT: Partial<Record<OrderStatus, string>> = {
  CONFIRMED: 'border-sky-400',
  COOKING: 'border-orange-400',
  READY: 'border-emerald-500',
}

function elapsedText(iso: string, now: number): string {
  const min = Math.floor((now - new Date(iso).getTime()) / 60000)
  if (!Number.isFinite(min) || min < 1) return '방금'
  if (min < 60) return `${min}분 경과`
  return `${Math.floor(min / 60)}시간 ${min % 60}분 경과`
}

interface Props {
  order: Order
  now: number
  flash: boolean
  pending: boolean
  error?: string
  onAdvance: (order: Order, next: NextStatus) => void
  onDismissError: (orderId: string) => void
}

export function OrderCard({ order, now, flash, pending, error, onAdvance, onDismissError }: Props) {
  const action = NEXT_ACTION[order.status]
  const late = now - new Date(order.createdAt).getTime() > 15 * 60000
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

      {error && (
        <div role="alert" className="mt-2 flex items-start justify-between gap-2 rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-800 ring-1 ring-rose-200">
          <span>{error}</span>
          <button type="button" className="shrink-0 font-bold" aria-label="오류 닫기" onClick={() => onDismissError(order.orderId)}>
            ✕
          </button>
        </div>
      )}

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
}
