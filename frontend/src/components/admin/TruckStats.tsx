import { won } from '../../lib/format'
import type { TruckRow } from './statsUtils'

const MEDAL = ['🥇', '🥈', '🥉']

/** 트럭별 표. 트럭 이름 아래에 매출 가로 막대를 함께 그린다(막대는 장식, 숫자는 표에 있다). */
export default function TruckStats({ rows, totalRevenue }: { rows: TruckRow[]; totalRevenue: number }) {
  const max = Math.max(1, ...rows.map((r) => r.revenue))
  return (
    <div className="-mx-1 overflow-x-auto">
      <table className="w-full min-w-[20rem] border-separate border-spacing-y-1 text-sm">
        <caption className="sr-only">트럭별 주문 수와 매출, 매출 많은 순</caption>
        <thead>
          <tr className="text-xs text-stone-500">
            <th scope="col" className="px-1 py-1 text-left font-semibold">
              트럭
            </th>
            <th scope="col" className="w-14 px-1 py-1 text-right font-semibold">
              주문
            </th>
            <th scope="col" className="w-28 px-1 py-1 text-right font-semibold">
              매출
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => {
            const pct = (r.revenue / max) * 100
            const share = totalRevenue > 0 ? Math.round((r.revenue / totalRevenue) * 100) : 0
            return (
              <tr key={r.truckId} className="align-top">
                <th scope="row" className="px-1 py-1.5 text-left font-normal">
                  <div className="flex items-center gap-1.5 font-semibold text-stone-800">
                    <span aria-hidden className="w-5 text-center text-xs text-stone-400">
                      {r.revenue > 0 && i < 3 ? MEDAL[i] : i + 1}
                    </span>
                    <span className="truncate">{r.name}</span>
                  </div>
                  <div className="mt-1 ml-6.5 flex items-center gap-2" aria-hidden>
                    <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-stone-100">
                      <div
                        className="h-full rounded-full bg-gradient-to-r from-brand-400 to-festa-pink transition-[width] duration-500"
                        style={{ width: `${r.revenue > 0 ? Math.max(pct, 2) : 0}%` }}
                      />
                    </div>
                    <span className="w-8 text-right text-[11px] text-stone-400 tabular-nums">{share}%</span>
                  </div>
                </th>
                <td className="px-1 py-1.5 text-right tabular-nums text-stone-700">{r.orders.toLocaleString('ko-KR')}</td>
                <td className="px-1 py-1.5 text-right font-semibold tabular-nums text-stone-900">{won(r.revenue)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
