// 트럭 목록. 영업 중인 트럭을 먼저 보여 주고, 닫힌 트럭은 흐리게(메뉴 구경은 가능).
import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../api'
import { useCart } from '../../cart'
import BottomBar from '../../components/customer/BottomBar'
import { menuEmoji } from '../../components/customer/emoji'
import { EmptyState, ErrorBox, PageLoading, PageTitle } from '../../components/ui'
import { won } from '../../lib/format'
import type { Truck } from '../../types'

function waitText(min: number): string {
  if (min <= 0) return '바로 받아요'
  return `약 ${min}분 대기`
}

export default function TruckList() {
  const { cart, totalQty, displayTotal } = useCart()
  const [trucks, setTrucks] = useState<Truck[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(() => {
    api
      .listTrucks()
      .then((list) => {
        setTrucks([...list].sort((a, b) => Number(b.open) - Number(a.open)))
        setError(null)
      })
      .catch((err: unknown) => setError(err instanceof Error ? err.message : '트럭 목록을 불러오지 못했습니다.'))
  }, [])

  useEffect(() => {
    load()
  }, [load])

  return (
    <div>
      <PageTitle sub="먹고 싶은 트럭을 골라 미리 주문하고, 픽업 번호가 뜨면 받아 가세요.">오늘의 푸드트럭</PageTitle>

      {error && <ErrorBox message={error} onRetry={load} />}
      {!trucks && !error && <PageLoading />}
      {trucks && trucks.length === 0 && <EmptyState icon="🚚" title="아직 영업 중인 트럭이 없어요." />}

      {trucks && trucks.length > 0 && (
        <ul className="grid gap-3 sm:grid-cols-2">
          {trucks.map((t) => (
            <li key={t.truckId}>
              <Link
                to={`/t/${t.truckId}`}
                className={`flex min-h-24 items-center gap-3 rounded-2xl bg-white p-4 shadow-sm ring-1 ring-stone-100 transition active:scale-[0.99] ${
                  t.open ? 'hover:ring-brand-300' : 'opacity-55 grayscale'
                }`}
              >
                <div aria-hidden className="flex h-16 w-16 shrink-0 items-center justify-center rounded-2xl bg-gradient-to-br from-festa-yellow/40 to-festa-pink/20 text-4xl">
                  {menuEmoji(t.name)}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <p className="truncate text-lg font-bold">{t.name}</p>
                    {t.open ? (
                      <span className="shrink-0 rounded-full bg-emerald-100 px-2 py-0.5 text-xs font-bold text-emerald-700">영업 중</span>
                    ) : (
                      <span className="shrink-0 rounded-full bg-stone-200 px-2 py-0.5 text-xs font-bold text-stone-600">준비 중</span>
                    )}
                  </div>
                  <p className="mt-0.5 truncate text-sm text-stone-500">📍 {t.location}</p>
                  {t.open && <p className="mt-1 text-sm font-semibold text-brand-700">⏱ {waitText(t.waitMinutes)}</p>}
                </div>
                <span aria-hidden className="text-xl text-stone-300">
                  ›
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}

      {cart.truckId && totalQty > 0 && (
        <BottomBar>
          <Link
            to={`/t/${cart.truckId}`}
            className="flex min-h-14 items-center gap-3 rounded-2xl bg-stone-900 px-4 py-3 text-white shadow-lg active:scale-[0.99]"
          >
            <span className="flex h-8 min-w-8 items-center justify-center rounded-full bg-brand-500 px-2 text-sm font-bold">{totalQty}</span>
            <span className="min-w-0 flex-1 truncate font-semibold">{cart.truckName} 장바구니</span>
            <span className="font-bold tabular-nums">{won(displayTotal)}</span>
            <span aria-hidden>›</span>
          </Link>
        </BottomBar>
      )}
    </div>
  )
}
