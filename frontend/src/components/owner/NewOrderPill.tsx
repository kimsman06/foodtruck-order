// 새 주문 알림 한 개. 주문이 몰려도 배너를 쌓지 않고 "새 주문 N건"으로 모은다.
import type { Order } from '../../types'

export interface PillState {
  count: number
  pickupNumber: Order['pickupNumber']
}

export function NewOrderPill({ pill, onOpen, onDismiss }: { pill: PillState | null; onOpen: () => void; onDismiss: () => void }) {
  return (
    <div className="pointer-events-none fixed inset-x-0 top-20 z-30 flex flex-col items-center gap-2 px-4" aria-live="polite">
      {pill && (
        <div className="pointer-events-auto flex w-full max-w-md items-stretch overflow-hidden rounded-2xl bg-gradient-to-r from-festa-pink to-brand-500 text-white shadow-lg ring-2 ring-white">
          <button type="button" onClick={onOpen} className="flex min-w-0 flex-1 items-center gap-3 px-5 py-3 text-left">
            <span className="text-3xl" aria-hidden>
              🔔
            </span>
            {pill.count === 1 ? (
              <span className="text-xl font-black">새 주문 #{pill.pickupNumber ?? '–'}</span>
            ) : (
              <span className="flex min-w-0 flex-col leading-tight">
                <span className="text-xl font-black tabular-nums">새 주문 {pill.count}건</span>
                <span className="text-sm font-semibold opacity-90 tabular-nums">최근 #{pill.pickupNumber ?? '–'}</span>
              </span>
            )}
            <span className="ml-auto shrink-0 text-sm font-semibold opacity-90">보기</span>
          </button>
          <button type="button" onClick={onDismiss} aria-label="알림 닫기" className="shrink-0 px-4 text-lg font-bold opacity-80 hover:opacity-100">
            ✕
          </button>
        </div>
      )}
    </div>
  )
}
