import type { CancelReason, OrderStatus } from '../types'

export const won = (n: number) => `${n.toLocaleString('ko-KR')}원`

export const STATUS_LABEL: Record<OrderStatus, string> = {
  PENDING: '접수 중',
  AWAITING_PAYMENT: '결제 대기',
  CONFIRMED: '결제 완료',
  COOKING: '조리 중',
  READY: '픽업 가능',
  COMPLETED: '픽업 완료',
  CANCELLED: '취소됨',
}

export const STATUS_COLOR: Record<OrderStatus, string> = {
  PENDING: 'bg-stone-100 text-stone-700',
  AWAITING_PAYMENT: 'bg-amber-100 text-amber-800',
  CONFIRMED: 'bg-sky-100 text-sky-800',
  COOKING: 'bg-orange-100 text-orange-800',
  READY: 'bg-emerald-100 text-emerald-800',
  COMPLETED: 'bg-stone-200 text-stone-600',
  CANCELLED: 'bg-rose-100 text-rose-700',
}

/** 고객 화면의 단계 표시 순서 */
export const PROGRESS_STEPS: OrderStatus[] = ['CONFIRMED', 'COOKING', 'READY', 'COMPLETED']

const CANCEL_REASON_TEXT: Record<CancelReason, string> = {
  SOLD_OUT: '재고가 부족해 주문이 취소되었습니다.',
  PAYMENT_TIMEOUT: '결제 시간이 지나 주문이 취소되었습니다.',
  PAYMENT_FAILED: '결제 승인이 거절되어 주문이 취소되었습니다.',
  PAYMENT_CANCELED: '결제를 취소해 주문이 취소되었습니다.',
  AMOUNT_MISMATCH: '결제 금액이 주문 금액과 달라 취소되었습니다. 결제는 환불됩니다.',
  CONFIRM_FAILED: '주문을 확정하지 못해 취소되었습니다. 결제는 환불됩니다.',
  UNKNOWN: '알 수 없는 오류로 주문이 취소되었습니다.',
}

export function cancelReasonText(reason?: string | null): string {
  if (!reason) return '주문이 취소되었습니다.'
  return CANCEL_REASON_TEXT[reason as CancelReason] ?? `주문이 취소되었습니다. (${reason})`
}

/** 시각 값(epoch ms 또는 ISO 문자열)을 ms로 바꾼다. */
export function toMs(t: number | string): number {
  return typeof t === 'number' ? t : new Date(t).getTime()
}

export function timeText(iso: number | string): string {
  const d = new Date(toMs(iso))
  return d.toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit' })
}

export function dateTimeText(iso: number | string): string {
  const d = new Date(toMs(iso))
  return d.toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

export function todayYmd(): string {
  const d = new Date()
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}
