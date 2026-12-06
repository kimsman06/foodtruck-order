// 결제 완료 → 조리 중 → 픽업 가능 → 픽업 완료 단계 표시
import { PROGRESS_STEPS, STATUS_LABEL } from '../../lib/format'
import type { OrderStatus } from '../../types'

const ICON: Partial<Record<OrderStatus, string>> = { CONFIRMED: '💳', COOKING: '🔥', READY: '🔔', COMPLETED: '🎉' }

export default function ProgressSteps({ status }: { status: OrderStatus }) {
  const current = PROGRESS_STEPS.indexOf(status)
  return (
    <ol className="flex items-start" aria-label="주문 진행 단계">
      {PROGRESS_STEPS.map((s, i) => {
        const done = current >= i
        const active = current === i
        return (
          <li key={s} className="relative flex flex-1 flex-col items-center text-center" aria-current={active ? 'step' : undefined}>
            {i > 0 && (
              <span
                aria-hidden
                className={`absolute top-5 right-1/2 h-1 w-full -translate-y-1/2 ${current >= i ? 'bg-brand-500' : 'bg-stone-200'}`}
              />
            )}
            <span
              className={`relative z-10 flex h-10 w-10 items-center justify-center rounded-full text-lg ring-4 ring-white transition ${
                done ? 'bg-brand-500 text-white' : 'bg-stone-200 text-stone-400'
              } ${active ? 'scale-110 shadow-lg shadow-brand-200' : ''}`}
            >
              {done ? ICON[s] : i + 1}
            </span>
            <span className={`mt-1.5 text-xs font-semibold ${active ? 'text-brand-700' : done ? 'text-stone-700' : 'text-stone-400'}`}>
              {STATUS_LABEL[s]}
            </span>
          </li>
        )
      })}
    </ol>
  )
}
