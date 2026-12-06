// 장바구니. 한 번에 한 트럭의 메뉴만 담는다. localStorage에 두어 새로고침·결제창 이동 뒤에도 남는다.
// idempotencyKey는 장바구니 내용이 바뀔 때만 새로 만든다: 같은 장바구니로 다시 주문하면 서버가 같은 주문을 돌려준다.
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { newIdempotencyKey } from './api'

export interface CartItem {
  menuId: string
  name: string
  price: number
  qty: number
}

export interface Cart {
  truckId: string | null
  truckName: string | null
  items: CartItem[]
  idempotencyKey: string
}

interface CartApi {
  cart: Cart
  totalQty: number
  /** 화면 표시용 합계. 실제 결제 금액은 서버의 totalAmount만 쓴다. */
  displayTotal: number
  /** 다른 트럭의 메뉴를 담으면 기존 장바구니를 비우고 담는다. */
  add(truck: { truckId: string; name: string }, item: Omit<CartItem, 'qty'>, qty?: number): void
  setQty(menuId: string, qty: number): void
  remove(menuId: string): void
  clear(): void
  /** 내용은 두고 멱등 키만 새로 만든다. 취소·실패 뒤 다시 주문할 때 쓴다(같은 키면 서버가 취소된 주문을 돌려준다). */
  renewKey(): void
}

const KEY = 'ft-cart-v1'
const empty = (): Cart => ({ truckId: null, truckName: null, items: [], idempotencyKey: newIdempotencyKey() })

function load(): Cart {
  try {
    const raw = localStorage.getItem(KEY)
    return raw ? (JSON.parse(raw) as Cart) : empty()
  } catch {
    return empty()
  }
}

const Ctx = createContext<CartApi | null>(null)

export function CartProvider({ children }: { children: ReactNode }) {
  const [cart, setCart] = useState<Cart>(load)

  useEffect(() => {
    localStorage.setItem(KEY, JSON.stringify(cart))
  }, [cart])

  const add = useCallback<CartApi['add']>((truck, item, qty = 1) => {
    setCart((c) => {
      const base = c.truckId && c.truckId !== truck.truckId ? empty() : c
      const existing = base.items.find((i) => i.menuId === item.menuId)
      const items = existing
        ? base.items.map((i) => (i.menuId === item.menuId ? { ...i, qty: i.qty + qty } : i))
        : [...base.items, { ...item, qty }]
      return { truckId: truck.truckId, truckName: truck.name, items, idempotencyKey: newIdempotencyKey() }
    })
  }, [])

  const setQty = useCallback((menuId: string, qty: number) => {
    setCart((c) => {
      const items = qty <= 0 ? c.items.filter((i) => i.menuId !== menuId) : c.items.map((i) => (i.menuId === menuId ? { ...i, qty } : i))
      return items.length ? { ...c, items, idempotencyKey: newIdempotencyKey() } : empty()
    })
  }, [])

  const remove = useCallback((menuId: string) => setQty(menuId, 0), [setQty])
  const clear = useCallback(() => setCart(empty()), [])
  const renewKey = useCallback(() => setCart((c) => ({ ...c, idempotencyKey: newIdempotencyKey() })), [])

  const value = useMemo<CartApi>(
    () => ({
      cart,
      totalQty: cart.items.reduce((s, i) => s + i.qty, 0),
      displayTotal: cart.items.reduce((s, i) => s + i.qty * i.price, 0),
      add,
      setQty,
      remove,
      clear,
      renewKey,
    }),
    [cart, add, setQty, remove, clear, renewKey],
  )
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useCart(): CartApi {
  const v = useContext(Ctx)
  if (!v) throw new Error('CartProvider 안에서만 쓸 수 있습니다.')
  return v
}

// 결제창으로 떠나기 전에 진행 중인 주문을 기억해 둔다(성공·실패 페이지와 결제 재시도에 씀).
const PENDING_KEY = 'ft-pending-order'
export interface PendingOrder {
  orderId: string
  totalAmount: number
  orderName: string
  customerKey: string
  idempotencyKey: string
}
export const pendingOrder = {
  get(): PendingOrder | null {
    try {
      return JSON.parse(sessionStorage.getItem(PENDING_KEY) ?? 'null') as PendingOrder | null
    } catch {
      return null
    }
  },
  set(p: PendingOrder) {
    sessionStorage.setItem(PENDING_KEY, JSON.stringify(p))
  },
  clear() {
    sessionStorage.removeItem(PENDING_KEY)
  },
}
