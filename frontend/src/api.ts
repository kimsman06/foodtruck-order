// REST API 클라이언트. 모의 모드이면 mockServer로, 아니면 /api로 보낸다.
// 화면 코드는 모드를 몰라도 되도록 이 파일의 api 객체만 쓴다.
import { auth } from './auth'
import { getConfig, isMock } from './config'
import { MockHttpError, mockServer } from './mock/mockServer'
import type {
  AdminLive,
  AdminStats,
  CreateOrderRequest,
  CreateOrderResponse,
  Menu,
  MenuUpdate,
  Order,
  OrderStatus,
  PaymentReport,
  Truck,
} from './types'

export class ApiError extends Error {
  status: number
  code: string
  /** 409 SOLD_OUT일 때 품절된 메뉴 */
  menuId?: string
  constructor(status: number, code: string, message: string, menuId?: string) {
    super(message)
    this.status = status
    this.code = code
    this.menuId = menuId
  }
}

const DEFAULT_MESSAGES: Record<number, string> = {
  400: '요청 내용을 확인해 주세요.',
  401: '로그인이 필요합니다.',
  403: '이 작업을 할 권한이 없습니다.',
  404: '찾을 수 없습니다.',
  409: '요청이 현재 상태와 맞지 않습니다.',
  429: '요청이 너무 많습니다. 잠시 뒤 다시 해 주세요.',
}

interface RequestOptions {
  method?: string
  body?: unknown
  auth?: boolean
  headers?: Record<string, string>
}

async function request<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = { ...opts.headers }
  if (opts.body !== undefined) headers['Content-Type'] = 'application/json'
  if (opts.auth) {
    const token = await auth().getIdToken()
    if (!token) throw new ApiError(401, 'UNAUTHORIZED', DEFAULT_MESSAGES[401])
    // Cognito 권한 부여자는 Bearer 없이 토큰 그대로를 받는다.
    headers.Authorization = token
  }
  let res: Response
  try {
    res = await fetch(getConfig().apiBase + path, {
      method: opts.method ?? 'GET',
      headers,
      body: opts.body === undefined ? undefined : JSON.stringify(opts.body),
    })
  } catch {
    throw new ApiError(0, 'NETWORK', '네트워크에 연결할 수 없습니다.')
  }
  const text = await res.text()
  const data = text ? (JSON.parse(text) as Record<string, unknown>) : {}
  if (!res.ok) {
    throw new ApiError(
      res.status,
      String(data.code ?? `HTTP_${res.status}`),
      String(data.message ?? DEFAULT_MESSAGES[res.status] ?? '서버 오류가 났습니다. 잠시 뒤 다시 해 주세요.'),
      typeof data.menuId === 'string' ? data.menuId : undefined,
    )
  }
  return data as T
}

/** 모의 서버 호출을 실제 호출과 같은 오류 형태로 감싼다. */
async function viaMock<T>(fn: (user: Awaited<ReturnType<ReturnType<typeof auth>['currentUser']>>) => Promise<T>): Promise<T> {
  const user = await auth().currentUser()
  try {
    return await fn(user)
  } catch (err) {
    if (err instanceof MockHttpError) {
      const b = err.body
      throw new ApiError(err.status, b.code, b.message, typeof b.menuId === 'string' ? b.menuId : undefined)
    }
    throw err
  }
}

export const api = {
  async listTrucks(): Promise<Truck[]> {
    if (isMock()) return viaMock(() => mockServer().listTrucks())
    return (await request<{ trucks: Truck[] }>('/trucks')).trucks
  },

  async getTruckMenus(truckId: string): Promise<{ truck: Truck; menus: Menu[] }> {
    if (isMock()) return viaMock(() => mockServer().getTruckMenus(truckId))
    return request(`/trucks/${encodeURIComponent(truckId)}/menus`)
  },

  /** 같은 idempotencyKey로 다시 보내면 서버가 같은 주문을 돌려준다(재시도 안전). */
  async createOrder(req: CreateOrderRequest, idempotencyKey: string): Promise<CreateOrderResponse> {
    if (isMock()) return viaMock((u) => mockServer().createOrder(u, req, idempotencyKey))
    return request('/orders', { method: 'POST', body: req, auth: true, headers: { 'Idempotency-Key': idempotencyKey } })
  },

  async getOrder(orderId: string): Promise<Order> {
    if (isMock()) return viaMock((u) => mockServer().getOrder(u, orderId))
    return (await request<{ order: Order }>(`/orders/${encodeURIComponent(orderId)}`, { auth: true })).order
  },

  async listMyOrders(): Promise<Order[]> {
    if (isMock()) return viaMock((u) => mockServer().listMyOrders(u))
    return (await request<{ orders: Order[] }>('/me/orders', { auth: true })).orders
  },

  async submitPayment(orderId: string, report: PaymentReport): Promise<{ orderId: string; status: OrderStatus }> {
    if (isMock()) return viaMock((u) => mockServer().submitPayment(u, orderId, report))
    return request(`/orders/${encodeURIComponent(orderId)}/payment`, { method: 'POST', body: report, auth: true })
  },

  async listOwnerOrders(status?: OrderStatus): Promise<Order[]> {
    if (isMock()) return viaMock((u) => mockServer().listOwnerOrders(u, status))
    const q = status ? `?status=${status}` : ''
    return (await request<{ orders: Order[] }>(`/owner/orders${q}`, { auth: true })).orders
  },

  async updateOrderStatus(orderId: string, status: 'COOKING' | 'READY' | 'COMPLETED'): Promise<{ orderId: string; status: OrderStatus }> {
    if (isMock()) return viaMock((u) => mockServer().updateOrderStatus(u, orderId, status))
    return request(`/orders/${encodeURIComponent(orderId)}/status`, { method: 'PATCH', body: { status }, auth: true })
  },

  async updateMenu(truckId: string, menuId: string, body: MenuUpdate): Promise<Menu> {
    if (isMock()) return viaMock((u) => mockServer().updateMenu(u, truckId, menuId, body))
    return request(`/trucks/${encodeURIComponent(truckId)}/menus/${encodeURIComponent(menuId)}`, { method: 'PUT', body, auth: true })
  },

  /** date: YYYY-MM-DD */
  async getAdminStats(date: string): Promise<AdminStats> {
    if (isMock()) return viaMock((u) => mockServer().getAdminStats(u, date))
    return request(`/admin/stats?date=${encodeURIComponent(date)}`, { auth: true })
  },

  async getAdminLive(): Promise<AdminLive> {
    if (isMock()) return viaMock((u) => mockServer().getAdminLive(u))
    return request('/admin/live', { auth: true })
  },
}

/** 모의 모드 전용 시연 조작. 실제 모드에서는 쓰지 않는다. */
export const mockControls = {
  expirePayment: (orderId: string) => mockServer().expirePayment(orderId),
  simulateIncomingOrder: (truckId: string) => mockServer().simulateIncomingOrder(truckId),
  /** 부하 시연 연습용: count건을 durationMs 동안 흘려 넣는다. 멈추는 함수를 돌려준다. */
  simulateRush: (truckId: string, count?: number, durationMs?: number) => mockServer().simulateRush(truckId, count, durationMs),
  reset: () => mockServer().reset(),
}

export function newIdempotencyKey(): string {
  return crypto.randomUUID()
}
