// 운영자 통계 화면의 데이터 정리. Athena 결과는 숫자가 문자열로 올 수 있어 모두 숫자로 바꾼다.
import type { AdminStats } from '../../types'

export interface TruckRow {
  truckId: string
  name: string
  orders: number
  revenue: number
}

export interface HourRow {
  hour: number
  orders: number
  revenue: number
}

const num = (v: unknown) => {
  const n = Number(v)
  return Number.isFinite(n) ? n : 0
}

export function truckRows(stats: AdminStats, names: Record<string, string>): TruckRow[] {
  return (stats.byTruck ?? [])
    .map((r) => ({ truckId: r.truckId, name: names[r.truckId] ?? r.truckId, orders: num(r.orders), revenue: num(r.revenue) }))
    .sort((a, b) => b.revenue - a.revenue || b.orders - a.orders || a.name.localeCompare(b.name, 'ko'))
}

/** 데이터가 있는 첫 시간부터 마지막 시간까지 빈 시간은 0으로 채워 돌려준다. */
export function hourRows(stats: AdminStats): HourRow[] {
  const map = new Map<number, HourRow>()
  for (const r of stats.byHour ?? []) {
    const h = Math.trunc(num(r.hour))
    if (h < 0 || h > 23) continue
    const prev = map.get(h) ?? { hour: h, orders: 0, revenue: 0 }
    map.set(h, { hour: h, orders: prev.orders + num(r.orders), revenue: prev.revenue + num(r.revenue) })
  }
  const active = [...map.values()].filter((r) => r.orders > 0 || r.revenue > 0).map((r) => r.hour)
  if (active.length === 0) return []
  const lo = Math.min(...active)
  const hi = Math.max(...active)
  const out: HourRow[] = []
  for (let h = lo; h <= hi; h++) out.push(map.get(h) ?? { hour: h, orders: 0, revenue: 0 })
  return out
}

export function totals(trucks: TruckRow[], hours: HourRow[]) {
  const src = trucks.length > 0 ? trucks : hours
  const orders = src.reduce((s, r) => s + r.orders, 0)
  const revenue = src.reduce((s, r) => s + r.revenue, 0)
  return { orders, revenue, avg: orders > 0 ? Math.round(revenue / orders) : null }
}

/** 막대 위 짧은 금액: 123,000 → 12.3만 */
export function shortWon(n: number): string {
  if (n >= 10000) return `${(n / 10000).toFixed(n >= 1000000 ? 0 : 1).replace(/\.0$/, '')}만`
  return n.toLocaleString('ko-KR')
}

export const hourLabel = (h: number) => `${h}시`
export const hourRange = (h: number) => `${h}:00~${h + 1}:00`
