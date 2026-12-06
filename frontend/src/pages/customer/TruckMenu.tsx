// 트럭 메뉴와 장바구니 담기. 품절(soldOut 또는 재고 0)은 담을 수 없고, 10초마다 다시 읽어 재고를 반영한다(MENU_STOCK은 보조).
import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../../api'
import { useCart } from '../../cart'
import BottomBar from '../../components/customer/BottomBar'
import MenuThumb from '../../components/customer/MenuThumb'
import QtyStepper from '../../components/customer/QtyStepper'
import { Button, EmptyState, ErrorBox, PageLoading } from '../../components/ui'
import { useOnReconnect, useRealtime } from '../../hooks'
import { won } from '../../lib/format'
import type { Menu, Truck } from '../../types'

const LOW_STOCK = 5


const MENU_REFRESH_MS = 10_000
export default function TruckMenu() {
  const { truckId = '' } = useParams()
  const { cart, totalQty, displayTotal, add, clear } = useCart()
  const [truck, setTruck] = useState<Truck | null>(null)
  const [menus, setMenus] = useState<Menu[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [picks, setPicks] = useState<Record<string, number>>({})
  const [conflict, setConflict] = useState<{ menu: Menu; qty: number } | null>(null)
  const [added, setAdded] = useState<string | null>(null)

  const load = useCallback(() => {
    api
      .getTruckMenus(truckId)
      .then((r) => {
        setTruck(r.truck)
        setMenus(r.menus)
        setError(null)
      })
      .catch((err: unknown) => setError(err instanceof Error ? err.message : '메뉴를 불러오지 못했습니다.'))
  }, [truckId])

  useEffect(() => {
    load()
  }, [load])

  // 계약: 재고는 MENU_STOCK에 기대지 않고, 화면이 열려 있는 동안 10초마다 다시 읽는다(로그인 안 한 손님 포함).
  // 탭이 숨겨져 있으면 건너뛴다.
  useEffect(() => {
    const t = setInterval(() => {
      if (document.visibilityState === 'visible') load()
    }, MENU_REFRESH_MS)
    return () => clearInterval(t)
  }, [load])

  useRealtime((m) => {
    if (m.type !== 'MENU_STOCK' || m.truckId !== truckId) return
    setMenus((list) => list?.map((x) => (x.menuId === m.menuId ? { ...x, stock: m.stock, soldOut: m.soldOut } : x)) ?? list)
  })
  useOnReconnect(load)

  // "담았어요" 표시는 잠깐만
  useEffect(() => {
    if (!added) return
    const t = setTimeout(() => setAdded(null), 1500)
    return () => clearTimeout(t)
  }, [added])

  if (error) return <ErrorBox message={error} onRetry={load} />
  if (!truck || !menus) return <PageLoading />

  const sameTruckCart = cart.truckId === truckId
  const otherTruckCart = !!cart.truckId && !sameTruckCart && cart.items.length > 0
  const inCart = (menuId: string) => (sameTruckCart ? (cart.items.find((i) => i.menuId === menuId)?.qty ?? 0) : 0)

  function doAdd(menu: Menu, qty: number) {
    if (!truck) return
    add({ truckId: truck.truckId, name: truck.name }, { menuId: menu.menuId, name: menu.name, price: menu.price }, qty)
    setPicks((p) => ({ ...p, [menu.menuId]: 1 }))
    setAdded(menu.menuId)
  }

  function tryAdd(menu: Menu, qty: number) {
    if (otherTruckCart) {
      setConflict({ menu, qty })
      return
    }
    doAdd(menu, qty)
  }

  return (
    <div>
      <div className="mb-4">
        <Link to="/" className="text-sm text-stone-500 hover:underline">
          ‹ 트럭 목록
        </Link>
        <h1 className="mt-1 text-2xl font-extrabold tracking-tight">{truck.name}</h1>
        <p className="mt-1 flex flex-wrap gap-x-3 text-sm text-stone-500">
          <span>📍 {truck.location}</span>
          {truck.open && <span className="font-semibold text-brand-700">⏱ {truck.waitMinutes > 0 ? `약 ${truck.waitMinutes}분 대기` : '바로 받아요'}</span>}
        </p>
      </div>

      {!truck.open && (
        <div className="mb-4 rounded-xl bg-stone-200 p-3 text-sm font-semibold text-stone-700">🌙 지금은 주문을 받지 않는 트럭이에요. 메뉴만 둘러볼 수 있어요.</div>
      )}
      {otherTruckCart && (
        <div className="mb-4 rounded-xl bg-amber-50 p-3 text-sm text-amber-900 ring-1 ring-amber-200">
          장바구니에 <b>{cart.truckName}</b> 메뉴가 담겨 있어요. 한 번에 한 트럭만 주문할 수 있어요.
        </div>
      )}

      {menus.length === 0 ? (
        <EmptyState icon="🍽️" title="등록된 메뉴가 없어요." />
      ) : (
        <ul className="grid gap-3">
          {menus.map((m) => {
            const soldOut = m.soldOut || m.stock <= 0
            const left = Math.max(0, m.stock - inCart(m.menuId))
            const canAdd = truck.open && !soldOut && left > 0
            const pick = Math.min(picks[m.menuId] ?? 1, Math.max(left, 1))
            const cartQty = inCart(m.menuId)
            return (
              <li key={m.menuId} className={`rounded-2xl bg-white p-3 shadow-sm ring-1 ring-stone-100 ${soldOut ? 'bg-stone-50' : ''}`}>
                <div className="flex gap-3">
                  <MenuThumb name={m.name} imageUrl={m.imageUrl} dim={soldOut} />
                  <div className="min-w-0 flex-1">
                    <p className={`font-bold ${soldOut ? 'text-stone-400' : ''}`}>{m.name}</p>
                    <p className={`text-lg font-extrabold tabular-nums ${soldOut ? 'text-stone-400' : 'text-stone-900'}`}>{won(m.price)}</p>
                    <div className="mt-1 flex flex-wrap gap-1.5 text-xs font-semibold">
                      {soldOut && <span className="rounded-full bg-stone-700 px-2 py-0.5 text-white">품절</span>}
                      {!soldOut && m.stock <= LOW_STOCK && <span className="rounded-full bg-festa-pink/15 px-2 py-0.5 text-festa-pink">{m.stock}개 남음</span>}
                      {cartQty > 0 && <span className="rounded-full bg-brand-100 px-2 py-0.5 text-brand-700">🛒 {cartQty}개 담음</span>}
                      {added === m.menuId && <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-emerald-700">담았어요!</span>}
                    </div>
                  </div>
                </div>
                {canAdd ? (
                  <div className="mt-3 flex items-center justify-between gap-2">
                    <QtyStepper value={pick} max={left} onChange={(v) => setPicks((p) => ({ ...p, [m.menuId]: v }))} label={`${m.name} 수량`} />
                    <Button className="flex-1" onClick={() => tryAdd(m, pick)}>
                      {won(m.price * pick)} 담기
                    </Button>
                  </div>
                ) : (
                  !soldOut &&
                  truck.open &&
                  left === 0 && <p className="mt-2 text-right text-xs text-stone-500">남은 재고를 모두 담았어요.</p>
                )}
              </li>
            )
          })}
        </ul>
      )}

      {sameTruckCart && totalQty > 0 && !conflict && (
        <BottomBar>
          <Link
            to="/checkout"
            className="flex min-h-14 items-center gap-3 rounded-2xl bg-brand-500 px-4 py-3 text-white shadow-lg shadow-brand-200 active:scale-[0.99]"
          >
            <span className="flex h-8 min-w-8 items-center justify-center rounded-full bg-white px-2 text-sm font-bold text-brand-600">{totalQty}</span>
            <span className="flex-1 text-lg font-bold">주문하기</span>
            <span className="font-bold tabular-nums">{won(displayTotal)}</span>
          </Link>
        </BottomBar>
      )}

      {conflict && (
        <div className="fixed inset-0 z-40 flex items-end justify-center bg-black/40" role="dialog" aria-modal="true" aria-labelledby="cart-conflict-title">
          <div className="w-full max-w-3xl rounded-t-3xl bg-white p-5 pb-[calc(1.25rem+env(safe-area-inset-bottom))] shadow-2xl">
            <p id="cart-conflict-title" className="text-lg font-bold">
              장바구니를 바꿀까요?
            </p>
            <p className="mt-2 text-stone-600">
              장바구니에 <b>{cart.truckName}</b> 메뉴가 {totalQty}개 담겨 있어요. 한 번에 한 트럭만 주문할 수 있어서, 장바구니를 비우고 <b>{conflict.menu.name}</b>을(를) 담아요.
            </p>
            <div className="mt-4 grid grid-cols-2 gap-2">
              <Button variant="secondary" className="min-h-12" onClick={() => setConflict(null)}>
                그대로 두기
              </Button>
              <Button
                className="min-h-12"
                onClick={() => {
                  clear()
                  doAdd(conflict.menu, conflict.qty)
                  setConflict(null)
                }}
              >
                비우고 담기
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
