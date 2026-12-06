// 주문 상태별 다음 단계 버튼.
import type { OrderStatus } from '../../types'

export type NextStatus = 'COOKING' | 'READY' | 'COMPLETED'

export const NEXT_ACTION: Partial<Record<OrderStatus, { next: NextStatus; label: string; className: string }>> = {
  CONFIRMED: { next: 'COOKING', label: '조리 시작', className: 'bg-orange-500 hover:bg-orange-600 active:bg-orange-700 disabled:bg-orange-300' },
  COOKING: { next: 'READY', label: '조리 완료', className: 'bg-emerald-600 hover:bg-emerald-700 active:bg-emerald-800 disabled:bg-emerald-300' },
  READY: { next: 'COMPLETED', label: '픽업 완료', className: 'bg-stone-700 hover:bg-stone-800 active:bg-stone-900 disabled:bg-stone-400' },
}
