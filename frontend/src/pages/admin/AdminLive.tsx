// /admin/live 운영자 실시간 현황. GET /api/admin/live를 5초마다 읽어 오늘 주문·결제·취소·매출과 트럭별 현황을 보여 준다.
// 부하 시연 녹화용 화면이라, 직전 조회 대비 증가분과 분당 주문 수, 최근 5분 흐름을 함께 그린다.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, mockControls } from '../../api'
import { Button, Card, ErrorBox, MockPanel, PageLoading, PageTitle } from '../../components/ui'
import { isMock } from '../../config'
import { won } from '../../lib/format'
import type { AdminLive as Live, LiveCounts } from '../../types'

const POLL_MS = 5000
/** 흐름 그래프와 분당 계산에 쓰는 표본: 5초 × 60 = 5분 */
const HISTORY = 60
const FETCH_TIMEOUT_MS = 8000

interface Sample {
  at: number
  totals: LiveCounts
}

const fmt = (n: number) => n.toLocaleString('ko-KR')

function clock(ms: number): string {
  return new Date(ms).toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

export default function AdminLive() {
  const [live, setLive] = useState<Live | null>(null)
  const [prev, setPrev] = useState<Live | null>(null)
  const [history, setHistory] = useState<Sample[]>([])
  const [error, setError] = useState<string | null>(null)
  const [fetchedAt, setFetchedAt] = useState<number | null>(null)
  const [names, setNames] = useState<Record<string, string>>({})
  const liveRef = useRef<Live | null>(null)

  useEffect(() => {
    api
      .listTrucks()
      .then((ts) => setNames(Object.fromEntries(ts.map((t) => [t.truckId, t.name]))))
      .catch(() => {})
  }, [])

  const load = useCallback(async () => {
    try {
      // 응답 없이 걸린 요청 하나 때문에 폴링 전체가 멈추지 않도록 시간 제한을 둔다.
      const next = await Promise.race([
        api.getAdminLive(),
        new Promise<never>((_, reject) => setTimeout(() => reject(new Error('응답이 늦어 다시 시도합니다.')), FETCH_TIMEOUT_MS)),
      ])
      setPrev(liveRef.current)
      liveRef.current = next
      setLive(next)
      setFetchedAt(Date.now())
      setHistory((h) => [...h, { at: Date.now(), totals: next.totals }].slice(-HISTORY))
      setError(null)
    } catch (err) {
      setError(err instanceof Error && err.message ? err.message : '현황을 불러오지 못했습니다.')
    }
  }, [])

  // 조회가 끝난 뒤 다음 조회를 예약해서, 응답이 느려도 요청이 겹치지 않게 한다.
  // 녹화 화면은 창이 가려졌다고 잘못 판단되는 일이 있어서 숨김 여부와 상관없이 계속 읽고, 다시 보이면 바로 읽는다.
  useEffect(() => {
    let stopped = false
    let timer: ReturnType<typeof setTimeout>
    const run = async () => {
      clearTimeout(timer)
      await load()
      if (!stopped) timer = setTimeout(run, POLL_MS)
    }
    const onVisible = () => {
      if (document.visibilityState === 'visible') void run()
    }
    void run()
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      stopped = true
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [load])

  // 마지막 조회가 몇 초 전인지 보여 줘서, 멈추면 화면에서 바로 알 수 있게 한다.
  const [nowMs, setNowMs] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setNowMs(Date.now()), 1000)
    return () => clearInterval(t)
  }, [])
  const ageSec = fetchedAt ? Math.max(0, Math.round((nowMs - fetchedAt) / 1000)) : null

  // 분당 주문: 1분쯤 전 표본과 비교한다(표본이 1분보다 짧으면 있는 만큼으로 환산).
  const perMinute = useMemo(() => {
    if (history.length < 2) return null
    const last = history[history.length - 1]
    const base = [...history].reverse().find((s) => last.at - s.at >= 60_000) ?? history[0]
    const min = (last.at - base.at) / 60_000
    if (min <= 0) return null
    return Math.max(0, Math.round((last.totals.orders - base.totals.orders) / min))
  }, [history])

  const bars = useMemo(
    () =>
      history.slice(1).map((s, i) => ({
        at: s.at,
        orders: Math.max(0, s.totals.orders - history[i].totals.orders),
        cancelled: Math.max(0, s.totals.cancelled - history[i].totals.cancelled),
      })),
    [history],
  )

  const trucks = useMemo(() => {
    if (!live) return []
    const before = new Map((prev?.byTruck ?? []).map((t) => [t.truckId, t]))
    return [...live.byTruck]
      .sort((a, b) => b.orders - a.orders || b.revenue - a.revenue)
      .map((t) => ({ ...t, name: t.name ?? names[t.truckId] ?? t.truckId, delta: t.orders - (before.get(t.truckId)?.orders ?? t.orders) }))
  }, [live, prev, names])

  const d = (k: keyof LiveCounts) => (live && prev ? live.totals[k] - prev.totals[k] : 0)
  const lagSec = live && fetchedAt ? Math.max(0, Math.round((fetchedAt - live.updatedAt) / 1000)) : null

  return (
    <div>
      <PageTitle sub="이벤트로 바로 쌓는 오늘 집계 · 5초마다 갱신">
        <span className="inline-flex items-center gap-2">
          <span className={`inline-block h-3 w-3 rounded-full ${error ? 'bg-rose-500' : 'animate-pulse bg-emerald-500'}`} aria-hidden />
          실시간 현황
        </span>
      </PageTitle>

      <p className="-mt-2 mb-4 text-sm text-stone-500" aria-live="polite">
        {fetchedAt ? `${clock(fetchedAt)} 조회` : '불러오는 중…'}
        {ageSec !== null && ageSec > 12 && <span className="ml-2 font-semibold text-amber-700">· {ageSec}초째 갱신 없음</span>}
        {live && lagSec !== null && lagSec > 15 && <span className="ml-2 font-semibold text-amber-700">· 집계가 {lagSec}초 늦음</span>}
        {error && live && <span className="ml-2 font-semibold text-rose-600">· 갱신 실패, 다시 시도 중</span>}
      </p>

      {error && !live && <ErrorBox message={error} onRetry={() => void load()} />}
      {!live && !error && <PageLoading />}

      {live && (
        <div className={`space-y-4 ${error ? 'opacity-60' : ''}`}>
          <div className="grid grid-cols-2 gap-2 sm:gap-3 lg:grid-cols-5">
            <Tile label="주문" icon="🧾" value={fmt(live.totals.orders)} delta={d('orders')} tone="text-stone-900" />
            <Tile label="결제 완료" icon="✅" value={fmt(live.totals.confirmed)} delta={d('confirmed')} tone="text-emerald-700" />
            <Tile label="취소" icon="✖️" value={fmt(live.totals.cancelled)} delta={d('cancelled')} tone="text-rose-600" />
            <Tile label="매출" icon="💰" value={won(live.totals.revenue)} delta={d('revenue')} money tone="text-brand-700" />
            <Tile label="분당 주문" icon="⚡" value={perMinute === null ? '-' : fmt(perMinute)} tone="text-sky-700" sub="최근 1분" />
          </div>

          <Card>
            <h2 className="mb-2 flex items-baseline justify-between text-lg font-bold">
              <span>📈 최근 5분 주문 흐름</span>
              <span className="text-xs font-normal text-stone-400">5초마다 새 주문 수 · 분홍은 취소</span>
            </h2>
            <FlowChart bars={bars} />
          </Card>

          <Card>
            <h2 className="mb-2 flex items-baseline justify-between text-lg font-bold">
              <span>🚚 트럭별 현황</span>
              <span className="text-xs font-normal text-stone-400">주문 많은 순</span>
            </h2>
            {trucks.length === 0 ? (
              <p className="py-6 text-center text-sm text-stone-400">오늘 주문이 아직 없습니다.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-right text-sm tabular-nums">
                  <thead className="text-xs text-stone-500">
                    <tr className="border-b border-stone-100">
                      <th className="py-2 text-left font-semibold">트럭</th>
                      <th className="py-2 font-semibold">주문</th>
                      <th className="py-2 font-semibold">결제 완료</th>
                      <th className="py-2 font-semibold">취소</th>
                      <th className="py-2 font-semibold">매출</th>
                    </tr>
                  </thead>
                  <tbody>
                    {trucks.map((t) => (
                      <tr key={t.truckId} className="border-b border-stone-50 align-top last:border-0">
                        <td className="py-2.5 text-left">
                          <p className="font-bold text-stone-800">{t.name}</p>
                          {t.soldOutMenus && t.soldOutMenus.length > 0 && (
                            <p className="mt-1 flex flex-wrap gap-1">
                              {t.soldOutMenus.map((m) => (
                                <span key={m} className="rounded-full bg-stone-800 px-2 py-0.5 text-xs font-semibold text-white">
                                  품절 {m}
                                </span>
                              ))}
                            </p>
                          )}
                        </td>
                        <td className="py-2.5 text-base font-extrabold">
                          {fmt(t.orders)}
                          {t.delta > 0 && <span className="ml-1 text-xs font-bold text-emerald-600">+{fmt(t.delta)}</span>}
                        </td>
                        <td className="py-2.5 text-emerald-700">{fmt(t.confirmed)}</td>
                        <td className="py-2.5 text-rose-600">{fmt(t.cancelled)}</td>
                        <td className="py-2.5 font-semibold">{won(t.revenue)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
      )}

      {isMock() && <RushPanel truckIds={Object.keys(names)} />}
    </div>
  )
}

function Tile({ label, icon, value, delta = 0, money, sub, tone }: { label: string; icon: string; value: string; delta?: number; money?: boolean; sub?: string; tone: string }) {
  return (
    <div className="rounded-2xl bg-white p-3 shadow-sm ring-1 ring-stone-100 sm:p-4">
      <p className="flex items-center gap-1 text-xs font-semibold text-stone-500">
        <span aria-hidden>{icon}</span>
        {label}
      </p>
      <p className={`mt-1 text-2xl font-black tracking-tight tabular-nums break-all sm:text-3xl ${tone}`}>{value}</p>
      <p className="mt-0.5 h-4 text-xs font-bold text-emerald-600 tabular-nums">
        {delta > 0 ? `+${money ? won(delta) : fmt(delta)}` : <span className="font-normal text-stone-400">{sub}</span>}
      </p>
    </div>
  )
}

function FlowChart({ bars }: { bars: { at: number; orders: number; cancelled: number }[] }) {
  if (bars.length === 0) return <p className="py-8 text-center text-sm text-stone-400">조회가 쌓이면 그래프가 그려집니다.</p>
  const W = 600
  const H = 140
  const slot = W / (HISTORY - 1)
  const max = Math.max(5, ...bars.map((b) => b.orders))
  const offset = HISTORY - 1 - bars.length // 오른쪽 끝이 지금이 되도록 붙인다
  return (
    <svg viewBox={`0 0 ${W} ${H + 18}`} className="h-40 w-full" role="img" aria-label="최근 5분 동안 5초마다 들어온 주문 수">
      <line x1={0} y1={H} x2={W} y2={H} stroke="#e7e5e4" />
      <text x={0} y={10} fontSize={10} fill="#a8a29e">
        {max}건
      </text>
      {bars.map((b, i) => {
        const x = (offset + i) * slot + 1
        const h = (b.orders / max) * (H - 14)
        const hc = (Math.min(b.cancelled, b.orders) / max) * (H - 14)
        return (
          <g key={b.at}>
            <rect x={x} y={H - h} width={Math.max(2, slot - 2)} height={h} rx={2} fill="#f97316" />
            {hc > 0 && <rect x={x} y={H - hc} width={Math.max(2, slot - 2)} height={hc} rx={2} fill="#ec4899" />}
          </g>
        )
      })}
      <text x={0} y={H + 14} fontSize={10} fill="#a8a29e">
        5분 전
      </text>
      <text x={W} y={H + 14} fontSize={10} fill="#a8a29e" textAnchor="end">
        지금
      </text>
    </svg>
  )
}

/** 모의 모드 전용: 부하 시연 연습용 가상 주문 폭주 */
function RushPanel({ truckIds }: { truckIds: string[] }) {
  const [truckId, setTruckId] = useState('truck-01')
  const stopRef = useRef<(() => void) | null>(null)
  const [running, setRunning] = useState(false)
  useEffect(() => () => stopRef.current?.(), [])
  const start = (count: number, ms: number) => {
    stopRef.current?.()
    stopRef.current = mockControls.simulateRush(truckId, count, ms)
    setRunning(true)
    setTimeout(() => setRunning(false), ms + 10_000)
  }
  return (
    <MockPanel>
      <div className="flex flex-wrap items-center gap-2">
        <select value={truckId} onChange={(e) => setTruckId(e.target.value)} className="min-h-10 rounded-lg bg-white px-2 ring-1 ring-teal-200">
          {(truckIds.length ? truckIds : ['truck-01']).map((t) => (
            <option key={t}>{t}</option>
          ))}
        </select>
        <Button variant="secondary" onClick={() => start(200, 60_000)}>
          ⚡ 1분에 200건
        </Button>
        <Button variant="secondary" onClick={() => start(50, 3_000)}>
          💥 3초에 50건
        </Button>
        {running && (
          <Button
            variant="ghost"
            onClick={() => {
              stopRef.current?.()
              setRunning(false)
            }}
          >
            멈추기
          </Button>
        )}
      </div>
      <p className="mt-2 text-teal-800">재고가 없으면 품절 취소, 15%는 결제하지 않아 8초 뒤 시간 초과로 취소됩니다. 같은 브라우저의 사업자·고객 탭에 실시간으로 반영됩니다.</p>
    </MockPanel>
  )
}
