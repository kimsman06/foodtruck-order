import { won } from '../../lib/format'
import { hourLabel, hourRange, shortWon, type HourRow } from './statsUtils'

/** 시간대별 매출 세로 막대. 좁은 화면에서는 가로로 스크롤한다. */
export function HourlyChart({ rows }: { rows: HourRow[] }) {
  const max = Math.max(1, ...rows.map((r) => r.revenue))
  const peak = rows.reduce<HourRow | null>((p, r) => (r.revenue > 0 && (!p || r.revenue > p.revenue) ? r : p), null)
  return (
    <div>
      {peak && (
        <p className="mb-2 text-xs text-stone-500">
          가장 바쁜 시간 <b className="text-brand-700">{hourRange(peak.hour)}</b> · {won(peak.revenue)} · {peak.orders}건
        </p>
      )}
      <div className="-mx-1 overflow-x-auto pb-1">
        <ul className="flex min-w-max items-end gap-1.5 px-1" aria-label="시간대별 매출 막대 그래프">
          {rows.map((r) => {
            const pct = (r.revenue / max) * 100
            const isPeak = peak?.hour === r.hour
            const label = `${hourRange(r.hour)} 매출 ${won(r.revenue)}, 주문 ${r.orders}건`
            return (
              <li key={r.hour} className="flex w-10 flex-col items-center" aria-label={label} title={label}>
                <span className="mb-1 h-4 text-[10px] leading-4 font-semibold whitespace-nowrap text-stone-500 tabular-nums" aria-hidden>
                  {r.revenue > 0 ? shortWon(r.revenue) : ''}
                </span>
                <div className="flex h-40 w-full items-end rounded-t-lg bg-stone-50" aria-hidden>
                  <div
                    className={`w-full rounded-t-lg transition-[height] duration-500 ${isPeak ? 'bg-gradient-to-t from-brand-500 to-festa-pink' : 'bg-gradient-to-t from-brand-300 to-brand-400'}`}
                    style={{ height: `${r.revenue > 0 ? Math.max(pct, 2) : 0}%` }}
                  />
                </div>
                <span className="mt-1 text-xs font-semibold text-stone-700" aria-hidden>
                  {hourLabel(r.hour)}
                </span>
                <span className="text-[10px] text-stone-400 tabular-nums" aria-hidden>
                  {r.orders}건
                </span>
              </li>
            )
          })}
        </ul>
      </div>
    </div>
  )
}

export function HourlyTable({ rows }: { rows: HourRow[] }) {
  return (
    <table className="w-full text-sm">
      <caption className="sr-only">시간대별 주문 수와 매출</caption>
      <thead>
        <tr className="border-b border-stone-100 text-xs text-stone-500">
          <th scope="col" className="py-1.5 text-left font-semibold">
            시간
          </th>
          <th scope="col" className="py-1.5 text-right font-semibold">
            주문
          </th>
          <th scope="col" className="py-1.5 text-right font-semibold">
            매출
          </th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.hour} className="border-b border-stone-50 last:border-0">
            <th scope="row" className="py-1.5 text-left font-normal text-stone-700 tabular-nums">
              {hourRange(r.hour)}
            </th>
            <td className="py-1.5 text-right tabular-nums">{r.orders.toLocaleString('ko-KR')}</td>
            <td className="py-1.5 text-right font-semibold tabular-nums">{won(r.revenue)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
