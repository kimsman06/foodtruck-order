// 메모리 안의 모의 백엔드. 백엔드 배포 전에 전체 주문 흐름을 시연하기 위한 것.
// 상태는 localStorage에 저장하고, 다른 탭의 변경은 storage 이벤트로 받아 WebSocket 이벤트처럼 흘려보낸다.
// 그래서 탭 하나는 고객, 다른 탭은 사업자로 열면 실시간 흐름이 보인다.
import type { AuthUser } from '../auth'
import type {
  AdminLive,
  AdminStats,
  LiveCounts,
  CancelReason,
  CreateOrderRequest,
  CreateOrderResponse,
  Menu,
  MenuUpdate,
  Order,
  OrderStatus,
  PaymentReport,
  Truck,
  WsMessage,
} from '../types'
import { toMs } from '../lib/format'
import { SEED_MENUS, SEED_TRUCKS } from './seed'

function ymdOf(t: number | string): string {
  const d = new Date(toMs(t))
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

export const MOCK_PAYMENT_TIMEOUT_MS = 3 * 60 * 1000

interface StoredOrder extends Order {
  customerSub: string
  idempotencyKey: string
  paymentDeadline?: number
}

interface MockState {
  trucks: Truck[]
  menus: Record<string, Menu[]>
  orders: StoredOrder[]
  pickupSeq: Record<string, number>
}

const STATE_KEY = 'ft-mock-state-v1'

export class MockHttpError extends Error {
  status: number
  body: { code: string; message: string; [k: string]: unknown }
  constructor(status: number, body: { code: string; message: string; [k: string]: unknown }) {
    super(body.message)
    this.status = status
    this.body = body
  }
}

const clone = <T>(v: T): T => JSON.parse(JSON.stringify(v))
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))
const latency = () => sleep(150 + Math.random() * 250)

function randomId(len: number): string {
  const chars = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789'
  const buf = crypto.getRandomValues(new Uint8Array(len))
  return Array.from(buf, (b) => chars[b % chars.length]).join('')
}

function freshState(): MockState {
  return { trucks: clone(SEED_TRUCKS), menus: clone(SEED_MENUS), orders: [], pickupSeq: {} }
}

type Listener = (msg: WsMessage) => void

/** 토스 customerKey 규칙: 22~255자, 영문·숫자·-_=.@ */
const customerKeyOf = (sub: string) => 'ck_' + sub.padEnd(24, '0')

class MockServer {
  private state: MockState
  private listeners = new Set<Listener>()

  constructor() {
    this.state = this.load() ?? freshState()
    this.save()
    window.addEventListener('storage', (e) => {
      if (e.key === STATE_KEY && e.newValue) this.applyRemote(JSON.parse(e.newValue) as MockState)
    })
    // 결제 시간 초과 처리. 탭마다 돌지만 상태를 확인하고 바꾸므로 중복돼도 결과는 같다.
    setInterval(() => this.sweepTimeouts(), 1000)
  }

  // ---------- 저장과 이벤트 ----------

  private load(): MockState | null {
    try {
      const raw = localStorage.getItem(STATE_KEY)
      return raw ? (JSON.parse(raw) as MockState) : null
    } catch {
      return null
    }
  }

  private save() {
    localStorage.setItem(STATE_KEY, JSON.stringify(this.state))
  }

  /** 다른 탭에서 바뀐 주문을 이 탭의 구독자에게 이벤트로 알린다. */
  private applyRemote(next: MockState) {
    const before = new Map(this.state.orders.map((o) => [o.orderId, o.status]))
    this.state = next
    for (const o of next.orders) {
      const prev = before.get(o.orderId)
      if (prev === o.status) continue
      this.emitLocal(this.statusMessage(o))
      if (o.status === 'CONFIRMED') this.emitLocal({ type: 'NEW_ORDER', order: this.publicOrder(o) })
    }
  }

  subscribe(fn: Listener): () => void {
    this.listeners.add(fn)
    return () => this.listeners.delete(fn)
  }

  private emitLocal(msg: WsMessage) {
    for (const fn of this.listeners) fn(msg)
  }

  private statusMessage(o: StoredOrder): WsMessage {
    return {
      type: 'ORDER_STATUS',
      orderId: o.orderId,
      truckId: o.truckId,
      status: o.status,
      ...(o.pickupNumber != null ? { pickupNumber: o.pickupNumber } : {}),
      ...(o.cancelReason ? { cancelReason: o.cancelReason } : {}),
      at: new Date().toISOString(),
    }
  }

  private setStatus(o: StoredOrder, status: OrderStatus, cancelReason?: CancelReason) {
    o.status = status
    if (cancelReason) o.cancelReason = cancelReason
    if (status === 'CONFIRMED' && o.pickupNumber == null) {
      const n = (this.state.pickupSeq[o.truckId] ?? 100) + 1
      this.state.pickupSeq[o.truckId] = n
      o.pickupNumber = n
    }
    if (status === 'CANCELLED') this.restoreStock(o)
    this.save()
    this.emitLocal(this.statusMessage(o))
    if (status === 'CONFIRMED') this.emitLocal({ type: 'NEW_ORDER', order: this.publicOrder(o) })
  }

  private publicOrder(o: StoredOrder): Order {
    const { customerSub: _s, idempotencyKey: _k, paymentDeadline: _d, ...rest } = o
    return clone(rest)
  }

  private menu(truckId: string, menuId: string): Menu | undefined {
    return this.state.menus[truckId]?.find((m) => m.menuId === menuId)
  }

  private changeStock(truckId: string, menuId: string, delta: number) {
    const m = this.menu(truckId, menuId)
    if (!m) return
    m.stock = Math.max(0, m.stock + delta)
    m.soldOut = m.stock === 0
    this.emitLocal({ type: 'MENU_STOCK', truckId, menuId, stock: m.stock, soldOut: m.soldOut })
  }

  private restoreStock(o: StoredOrder) {
    for (const it of o.items) this.changeStock(o.truckId, it.menuId, it.qty)
  }

  private sweepTimeouts() {
    const now = Date.now()
    for (const o of this.state.orders) {
      if (o.status === 'AWAITING_PAYMENT' && o.paymentDeadline && o.paymentDeadline < now) {
        this.setStatus(o, 'CANCELLED', 'PAYMENT_TIMEOUT')
      }
    }
  }

  private findOrder(orderId: string): StoredOrder {
    const o = this.state.orders.find((x) => x.orderId === orderId)
    if (!o) throw new MockHttpError(404, { code: 'NOT_FOUND', message: '주문을 찾을 수 없습니다.' })
    return o
  }

  private requireUser(user: AuthUser | null): AuthUser {
    if (!user) throw new MockHttpError(401, { code: 'UNAUTHORIZED', message: '로그인이 필요합니다.' })
    return user
  }

  private requireOwner(user: AuthUser | null, truckId: string): AuthUser {
    const u = this.requireUser(user)
    if (!u.groups.includes('owners') || u.truckId !== truckId)
      throw new MockHttpError(403, { code: 'FORBIDDEN', message: '권한이 없습니다.' })
    return u
  }

  // ---------- REST 대응 ----------

  async listTrucks(): Promise<Truck[]> {
    await latency()
    return clone(this.state.trucks)
  }

  async getTruckMenus(truckId: string): Promise<{ truck: Truck; menus: Menu[] }> {
    await latency()
    const truck = this.state.trucks.find((t) => t.truckId === truckId)
    if (!truck) throw new MockHttpError(404, { code: 'NOT_FOUND', message: '트럭을 찾을 수 없습니다.' })
    return clone({ truck, menus: this.state.menus[truckId] ?? [] })
  }

  async createOrder(user: AuthUser | null, req: CreateOrderRequest, idempotencyKey: string): Promise<CreateOrderResponse> {
    await latency()
    const u = this.requireUser(user)
    const toResponse = (o: StoredOrder): CreateOrderResponse => ({
      orderId: o.orderId,
      status: o.status,
      totalAmount: o.totalAmount,
      orderName: o.orderName ?? '',
      customerKey: customerKeyOf(u.sub),
    })
    // 같은 멱등 키로 다시 오면 이전 주문을 그대로 돌려준다.
    const dup = this.state.orders.find((o) => o.idempotencyKey === idempotencyKey && o.customerSub === u.sub)
    if (dup) return toResponse(dup)

    const truck = this.state.trucks.find((t) => t.truckId === req.truckId)
    if (!truck) throw new MockHttpError(404, { code: 'NOT_FOUND', message: '트럭을 찾을 수 없습니다.' })
    if (!truck.open) throw new MockHttpError(409, { code: 'TRUCK_CLOSED', message: '지금은 주문을 받지 않는 트럭입니다.' })
    if (!req.items.length) throw new MockHttpError(400, { code: 'EMPTY_ORDER', message: '메뉴를 담아 주세요.' })

    for (const it of req.items) {
      const m = this.menu(req.truckId, it.menuId)
      if (!m || m.soldOut || m.stock < it.qty)
        throw new MockHttpError(409, { code: 'SOLD_OUT', menuId: it.menuId, message: `${m?.name ?? '메뉴'}의 재고가 부족합니다.` })
    }

    // 금액은 서버(여기서는 모의 서버)가 계산한다.
    const items = req.items.map((it) => {
      const m = this.menu(req.truckId, it.menuId)!
      return { menuId: it.menuId, name: m.name, qty: it.qty, unitPrice: m.price }
    })
    const totalAmount = items.reduce((s, it) => s + it.unitPrice * it.qty, 0)
    const totalQty = items.reduce((s, it) => s + it.qty, 0)
    const orderName = totalQty > items[0].qty ? `${items[0].name} 외 ${totalQty - items[0].qty}건` : items[0].name

    const order: StoredOrder = {
      orderId: 'ord_' + randomId(20),
      truckId: req.truckId,
      truckName: truck.name,
      items,
      totalAmount,
      orderName,
      status: 'PENDING',
      createdAt: Date.now(),
      customerSub: u.sub,
      idempotencyKey,
    }
    for (const it of items) this.changeStock(req.truckId, it.menuId, -it.qty)
    this.state.orders.unshift(order)
    this.save()

    // Saga의 재고 예약이 끝나면 결제 대기로 넘어간다.
    setTimeout(() => {
      const o = this.state.orders.find((x) => x.orderId === order.orderId)
      if (o?.status !== 'PENDING') return
      o.paymentDeadline = Date.now() + MOCK_PAYMENT_TIMEOUT_MS
      this.setStatus(o, 'AWAITING_PAYMENT')
    }, 700)

    return toResponse(order)
  }

  async getOrder(user: AuthUser | null, orderId: string): Promise<Order> {
    await latency()
    const u = this.requireUser(user)
    const o = this.findOrder(orderId)
    const isOwner = u.groups.includes('owners') && u.truckId === o.truckId
    if (o.customerSub !== u.sub && !isOwner && !u.groups.includes('admins'))
      throw new MockHttpError(403, { code: 'FORBIDDEN', message: '권한이 없습니다.' })
    const order = this.publicOrder(o)
    // 계약: 주문한 고객에게만 customerKey와 paymentDeadline을 준다.
    if (o.customerSub === u.sub) {
      order.customerKey = customerKeyOf(u.sub)
      if (o.paymentDeadline) order.paymentDeadline = o.paymentDeadline
    }
    return order
  }

  async listMyOrders(user: AuthUser | null): Promise<Order[]> {
    await latency()
    const u = this.requireUser(user)
    return this.state.orders.filter((o) => o.customerSub === u.sub).map((o) => this.publicOrder(o))
  }

  async submitPayment(user: AuthUser | null, orderId: string, report: PaymentReport): Promise<{ orderId: string; status: OrderStatus }> {
    await latency()
    const u = this.requireUser(user)
    const o = this.findOrder(orderId)
    if (o.customerSub !== u.sub) throw new MockHttpError(403, { code: 'FORBIDDEN', message: '권한이 없습니다.' })
    if (o.status !== 'AWAITING_PAYMENT')
      throw new MockHttpError(409, { code: 'NOT_AWAITING_PAYMENT', status: o.status, message: '이미 처리된 주문입니다.' })

    if (report.result === 'fail') {
      // 토스 failUrl의 PAY_PROCESS_CANCELED는 고객이 결제창에서 취소한 경우다.
      const reason: CancelReason = report.code === 'PAY_PROCESS_CANCELED' ? 'PAYMENT_CANCELED' : 'PAYMENT_FAILED'
      setTimeout(() => this.setStatus(o, 'CANCELLED', reason), 500)
    } else if (report.amount !== o.totalAmount) {
      // 서버는 금액이 다르면 승인하지 않고 취소한다.
      setTimeout(() => this.setStatus(o, 'CANCELLED', 'AMOUNT_MISMATCH'), 500)
    } else {
      setTimeout(() => this.setStatus(o, 'CONFIRMED'), 1200)
    }
    return { orderId, status: o.status }
  }

  async listOwnerOrders(user: AuthUser | null, status?: OrderStatus): Promise<Order[]> {
    await latency()
    const u = this.requireUser(user)
    if (!u.groups.includes('owners') || !u.truckId) throw new MockHttpError(403, { code: 'FORBIDDEN', message: '권한이 없습니다.' })
    return this.state.orders
      .filter((o) => o.truckId === u.truckId && (!status || o.status === status))
      .map((o) => this.publicOrder(o))
  }

  async updateOrderStatus(user: AuthUser | null, orderId: string, status: OrderStatus): Promise<{ orderId: string; status: OrderStatus }> {
    await latency()
    const o = this.findOrder(orderId)
    this.requireOwner(user, o.truckId)
    const allowed: Partial<Record<OrderStatus, OrderStatus>> = { CONFIRMED: 'COOKING', COOKING: 'READY', READY: 'COMPLETED' }
    if (allowed[o.status] !== status)
      throw new MockHttpError(409, { code: 'INVALID_TRANSITION', message: `${o.status}에서 ${status}로 바꿀 수 없습니다.` })
    this.setStatus(o, status)
    return { orderId, status }
  }

  async updateMenu(user: AuthUser | null, truckId: string, menuId: string, body: MenuUpdate): Promise<Menu> {
    await latency()
    this.requireOwner(user, truckId)
    const m = this.menu(truckId, menuId)
    if (!m) throw new MockHttpError(404, { code: 'NOT_FOUND', message: '메뉴를 찾을 수 없습니다.' })
    if (!body.name.trim() || body.price < 0 || body.stock < 0 || !Number.isInteger(body.price) || !Number.isInteger(body.stock))
      throw new MockHttpError(400, { code: 'INVALID_INPUT', message: '이름, 가격, 재고를 확인해 주세요.' })
    m.name = body.name.trim()
    m.price = body.price
    m.stock = body.stock
    m.soldOut = body.stock === 0
    this.save()
    this.emitLocal({ type: 'MENU_STOCK', truckId, menuId, stock: m.stock, soldOut: m.soldOut })
    return clone(m)
  }

  async getAdminStats(user: AuthUser | null, date: string): Promise<AdminStats> {
    await sleep(600) // Athena 쿼리처럼 조금 느리게
    const u = this.requireUser(user)
    if (!u.groups.includes('admins')) throw new MockHttpError(403, { code: 'FORBIDDEN', message: '권한이 없습니다.' })

    // 날짜로 고정된 난수 기반 기본 데이터 + 그날 모의 주문
    let seed = Array.from(date).reduce((h, c) => (h * 33 + c.charCodeAt(0)) >>> 0, 5381)
    const rand = () => ((seed = (seed * 1103515245 + 12345) >>> 0) % 1000) / 1000
    const byTruck = new Map(this.state.trucks.map((t) => [t.truckId, { truckId: t.truckId, orders: 0, revenue: 0 }]))
    const byHour = new Map<number, { hour: number; orders: number; revenue: number }>()
    for (let h = 10; h <= 21; h++) byHour.set(h, { hour: h, orders: 0, revenue: 0 })

    for (const t of this.state.trucks) {
      if (!t.open) continue
      for (let h = 10; h <= 21; h++) {
        const peak = h === 12 || h === 13 || h === 18 || h === 19 ? 3 : 1
        const n = Math.floor(rand() * 6 * peak)
        const rev = n * (4000 + Math.floor(rand() * 4) * 500)
        byTruck.get(t.truckId)!.orders += n
        byTruck.get(t.truckId)!.revenue += rev
        byHour.get(h)!.orders += n
        byHour.get(h)!.revenue += rev
      }
    }
    for (const o of this.state.orders) {
      if (ymdOf(o.createdAt) !== date || !['CONFIRMED', 'COOKING', 'READY', 'COMPLETED'].includes(o.status)) continue
      const h = new Date(toMs(o.createdAt)).getHours()
      const bt = byTruck.get(o.truckId)
      if (bt) {
        bt.orders += 1
        bt.revenue += o.totalAmount
      }
      const bh = byHour.get(h) ?? { hour: h, orders: 0, revenue: 0 }
      bh.orders += 1
      bh.revenue += o.totalAmount
      byHour.set(h, bh)
    }
    return {
      byTruck: [...byTruck.values()],
      byHour: [...byHour.values()].sort((a, b) => a.hour - b.hour),
    }
  }

  // ---------- 시연용 조작 (모의 모드 전용 UI에서 사용) ----------

  /** 결제 대기 중인 주문을 바로 시간 초과로 취소한다. */
  expirePayment(orderId: string) {
    const o = this.state.orders.find((x) => x.orderId === orderId)
    if (o?.status === 'AWAITING_PAYMENT') this.setStatus(o, 'CANCELLED', 'PAYMENT_TIMEOUT')
  }

  /** 사업자 보드 시연용: 가상의 고객이 결제까지 마친 주문을 하나 만든다. */
  simulateIncomingOrder(truckId: string) {
    const menus = (this.state.menus[truckId] ?? []).filter((m) => !m.soldOut)
    if (!menus.length) return
    const picks = menus.slice(0, 1 + Math.floor(Math.random() * Math.min(2, menus.length)))
    const items = picks.map((m) => ({ menuId: m.menuId, name: m.name, unitPrice: m.price, qty: 1 + Math.floor(Math.random() * 2) }))
    for (const it of items) this.changeStock(truckId, it.menuId, -it.qty)
    const o: StoredOrder = {
      orderId: 'ord_' + randomId(20),
      truckId,
      truckName: this.state.trucks.find((t) => t.truckId === truckId)?.name,
      items,
      totalAmount: items.reduce((s, it) => s + it.unitPrice * it.qty, 0),
      orderName: items[0].name + (items.length > 1 ? ` 외 ${items.length - 1}건` : ''),
      status: 'AWAITING_PAYMENT',
      createdAt: Date.now(),
      customerSub: 'mock-guest',
      idempotencyKey: randomId(16),
    }
    this.state.orders.unshift(o)
    this.setStatus(o, 'CONFIRMED')
  }

  async getAdminLive(user: AuthUser | null): Promise<AdminLive> {
    await latency()
    const u = this.requireUser(user)
    if (!u.groups.includes('admins')) throw new MockHttpError(403, { code: 'FORBIDDEN', message: '권한이 없습니다.' })
    const today = ymdOf(Date.now())
    const zero = (): LiveCounts => ({ orders: 0, confirmed: 0, cancelled: 0, revenue: 0 })
    const totals = zero()
    const byTruck = new Map(this.state.trucks.map((t) => [t.truckId, { truckId: t.truckId, ...zero() }]))
    const PAID: OrderStatus[] = ['CONFIRMED', 'COOKING', 'READY', 'COMPLETED']
    for (const o of this.state.orders) {
      if (ymdOf(o.createdAt) !== today) continue
      const bt = byTruck.get(o.truckId)
      for (const c of bt ? [totals, bt] : [totals]) {
        c.orders += 1
        if (PAID.includes(o.status)) {
          c.confirmed += 1
          c.revenue += o.totalAmount
        }
        if (o.status === 'CANCELLED') c.cancelled += 1
      }
    }
    return {
      updatedAt: Date.now(),
      totals,
      byTruck: [...byTruck.values()].map((t) => ({
        ...t,
        soldOutMenus: (this.state.menus[t.truckId] ?? []).filter((m) => m.soldOut || m.stock <= 0).map((m) => m.name),
      })),
    }
  }

  /**
   * 부하 시연 연습용 가상 주문 폭주. 실제 L-1~L-4와 비슷하게
   * 재고가 없으면 SOLD_OUT으로 취소, 일부는 결제하지 않아 잠시 뒤 PAYMENT_TIMEOUT, 나머지는 잠깐 뒤 결제 완료.
   * 다른 탭이 상태를 덮어쓸 수 있으니 타이머에서는 주문을 id로 다시 찾는다.
   */
  simulateRush(truckId: string, count = 200, durationMs = 60_000): () => void {
    const timers = new Set<ReturnType<typeof setTimeout>>()
    const later = (fn: () => void, ms: number) => {
      const t = setTimeout(() => {
        timers.delete(t)
        fn()
      }, ms)
      timers.add(t)
    }
    const find = (id: string) => this.state.orders.find((x) => x.orderId === id)
    let sent = 0
    const tick = setInterval(() => {
      if (sent++ >= count) {
        clearInterval(tick)
        return
      }
      const menus = this.state.menus[truckId] ?? []
      if (!menus.length) return
      const m = menus[Math.floor(Math.random() * menus.length)]
      const qty = 1 + (Math.random() < 0.3 ? 1 : 0)
      const o: StoredOrder = {
        orderId: 'ord_' + randomId(20),
        truckId,
        truckName: this.state.trucks.find((t) => t.truckId === truckId)?.name,
        items: [{ menuId: m.menuId, name: m.name, unitPrice: m.price, qty }],
        totalAmount: m.price * qty,
        orderName: m.name,
        status: 'AWAITING_PAYMENT',
        createdAt: Date.now(),
        customerSub: 'mock-rush',
        idempotencyKey: randomId(16),
      }
      this.state.orders.unshift(o)
      if (m.stock < qty) {
        // 재고를 잡지 못했으니 되돌릴 재고도 없다(setStatus의 restoreStock을 피한다).
        o.status = 'CANCELLED'
        o.cancelReason = 'SOLD_OUT'
        this.save()
        this.emitLocal(this.statusMessage(o))
        return
      }
      this.changeStock(truckId, m.menuId, -qty)
      this.save()
      const id = o.orderId
      if (Math.random() < 0.15) {
        later(() => {
          const cur = find(id)
          if (cur?.status === 'AWAITING_PAYMENT') this.setStatus(cur, 'CANCELLED', 'PAYMENT_TIMEOUT')
        }, 8000)
      } else {
        later(() => {
          const cur = find(id)
          if (cur?.status === 'AWAITING_PAYMENT') this.setStatus(cur, 'CONFIRMED')
        }, 300 + Math.random() * 1500)
      }
    }, Math.max(20, durationMs / count))
    return () => {
      clearInterval(tick)
      for (const t of timers) clearTimeout(t)
      timers.clear()
    }
  }

  /** 모의 데이터를 처음 상태로 되돌린다. */
  reset() {
    this.state = freshState()
    this.save()
  }
}

let instance: MockServer | null = null
export function mockServer(): MockServer {
  instance ??= new MockServer()
  return instance
}
