import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../../api'
import { HourlyChart, HourlyTable } from '../../components/admin/HourlyChart'
import StatTile from '../../components/admin/StatTile'
import TruckStats from '../../components/admin/TruckStats'
import { hourRows, totals, truckRows } from '../../components/admin/statsUtils'
import { Button, Card, EmptyState, ErrorBox, PageLoading, PageTitle } from '../../components/ui'
import { todayYmd, won } from '../../lib/format'
import type { AdminStats as Stats } from '../../types'

function dateText(ymd: string): string {
  const [y, m, d] = ymd.split('-').map(Number)
  if (!y || !m || !d) return ymd
  return new Date(y, m - 1, d).toLocaleDateString('ko-KR', { month: 'long', day: 'numeric', weekday: 'short' })
}

export default function AdminStats() {
  const today = todayYmd()
  const [date, setDate] = useState(today)
  const [stats, setStats] = useState<Stats | null>(null)
  const [statsDate, setStatsDate] = useState<string | null>(null)
  const [names, setNames] = useState<Record<string, string>>({})
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [fetchedAt, setFetchedAt] = useState<Date | null>(null)
  const reqId = useRef(0)

  // 트럭 이름은 한 번만 읽는다. 실패해도 truckId로 보여 주면 되니 조용히 넘어간다.
  useEffect(() => {
    api
      .listTrucks()
      .then((ts) => setNames(Object.fromEntries(ts.map((t) => [t.truckId, t.name]))))
      .catch(() => {})
  }, [])

  const load = useCallback(async (d: string) => {
    const id = ++reqId.current
    setLoading(true)
    setError(null)
    try {
      const s = await api.getAdminStats(d)
      if (id !== reqId.current) return // 그사이 날짜를 바꿨으면 버린다
      setStats(s)
      setStatsDate(d)
      setFetchedAt(new Date())
    } catch (err) {
      if (id !== reqId.current) return
      setError(err instanceof Error && err.message ? err.message : '통계를 불러오지 못했습니다.')
    } finally {
      if (id === reqId.current) setLoading(false)
    }
  }, [])

  useEffect(() => {
    if (/^\d{4}-\d{2}-\d{2}$/.test(date)) void load(date)
  }, [date, load])

  const trucks = useMemo(() => (stats ? truckRows(stats, names) : []), [stats, names])
  const hours = useMemo(() => (stats ? hourRows(stats) : []), [stats])
  const sum = useMemo(() => totals(trucks, hours), [trucks, hours])
  const isEmpty = !!stats && sum.orders === 0 && sum.revenue === 0
  const stale = statsDate !== date // 화면의 데이터가 고른 날짜와 다르다(불러오는 중이거나 실패)

  return (
    <div>
      <PageTitle sub="결제 완료된 주문 기준 · 트럭별, 시간대별 매출">📊 매출 통계</PageTitle>

      <Card className="mb-4">
        <div className="flex flex-wrap items-end gap-2">
          <label className="min-w-0 flex-1">
            <span className="mb-1 block text-xs font-semibold text-stone-500">날짜</span>
            <input
              type="date"
              value={date}
              max={today}
              onChange={(e) => e.target.value && setDate(e.target.value)}
              className="block min-h-11 w-full rounded-xl bg-stone-50 px-3 py-2 text-base ring-1 ring-stone-200 focus:bg-white focus:ring-2 focus:ring-brand-400 focus:outline-none"
            />
          </label>
          {date !== today && (
            <Button variant="ghost" onClick={() => setDate(today)}>
              오늘
            </Button>
          )}
          <Button variant="secondary" onClick={() => void load(date)} loading={loading}>
            {loading ? '조회 중' : '↻ 새로고침'}
          </Button>
        </div>
        <p className="mt-2 text-xs text-stone-400" aria-live="polite">
          {loading
            ? '집계 중입니다. Athena 조회라 몇 초 걸릴 수 있어요…'
            : fetchedAt
              ? `${dateText(statsDate ?? date)} · ${fetchedAt.toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit', second: '2-digit' })} 기준`
              : ''}
        </p>
      </Card>

      {error && (
        <div className="mb-4">
          <ErrorBox message={error} onRetry={() => void load(date)} />
        </div>
      )}

      {!stats && loading && <PageLoading />}

      {stats && isEmpty && !stale && (
        <EmptyState icon="🌙" title={`${dateText(date)}에는 주문이 없습니다.`}>
          다른 날짜를 고르거나 잠시 뒤 새로고침해 보세요.
        </EmptyState>
      )}

      {stats && !isEmpty && (!stale || loading) && (
        <div className={`space-y-4 transition-opacity ${stale ? 'opacity-50' : ''}`} aria-busy={loading}>
          <div className="grid grid-cols-3 gap-2 sm:gap-3">
            <StatTile icon="🧾" label="총 주문" value={`${sum.orders.toLocaleString('ko-KR')}건`} tone="teal" />
            <StatTile icon="💰" label="총 매출" value={won(sum.revenue)} tone="brand" />
            <StatTile icon="🍢" label="객단가" value={sum.avg === null ? '-' : won(sum.avg)} sub="매출 ÷ 주문" tone="pink" />
          </div>

          <Card>
            <h2 className="mb-2 flex items-baseline justify-between text-lg font-bold">
              <span>🚚 트럭별 매출</span>
              <span className="text-xs font-normal text-stone-400">{trucks.length}개 트럭 · 매출 많은 순</span>
            </h2>
            {trucks.length > 0 ? (
              <TruckStats rows={trucks} totalRevenue={sum.revenue} />
            ) : (
              <p className="py-6 text-center text-sm text-stone-400">트럭별 데이터가 없습니다.</p>
            )}
          </Card>

          <Card>
            <h2 className="mb-2 text-lg font-bold">⏰ 시간대별 매출</h2>
            {hours.length > 0 ? (
              <>
                <HourlyChart rows={hours} />
                <details className="mt-3 rounded-xl bg-stone-50 px-3 py-2">
                  <summary className="cursor-pointer text-sm font-semibold text-stone-600">표로 보기</summary>
                  <div className="mt-2">
                    <HourlyTable rows={hours} />
                  </div>
                </details>
              </>
            ) : (
              <p className="py-6 text-center text-sm text-stone-400">시간대별 데이터가 없습니다.</p>
            )}
          </Card>
        </div>
      )}
    </div>
  )
}
