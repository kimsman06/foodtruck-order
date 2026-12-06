// docs/PLAN.md의 REST·WebSocket 계약을 옮긴 타입.

export type OrderStatus =
  | 'PENDING'
  | 'AWAITING_PAYMENT'
  | 'CONFIRMED'
  | 'COOKING'
  | 'READY'
  | 'COMPLETED'
  | 'CANCELLED'

export type Role = 'customers' | 'owners' | 'admins'

export interface Truck {
  truckId: string
  name: string
  location: string
  waitMinutes: number
  open: boolean
}

export interface Menu {
  menuId: string
  name: string
  price: number
  stock: number
  soldOut: boolean
  imageUrl?: string | null
}

/** 주문 시점의 이름과 가격(PLAN '응답 세부 규칙'). 메뉴가 나중에 바뀌어도 그대로다. */
export interface OrderItem {
  menuId: string
  name: string
  qty: number
  unitPrice: number
}

export type CancelReason =
  | 'SOLD_OUT'
  | 'PAYMENT_TIMEOUT'
  | 'PAYMENT_FAILED'
  | 'PAYMENT_CANCELED'
  | 'AMOUNT_MISMATCH'
  | 'CONFIRM_FAILED'
  | 'UNKNOWN'


export interface Order {
  orderId: string
  truckId: string
  items: OrderItem[]
  totalAmount: number
  status: OrderStatus
  /** 실제 백엔드는 epoch ms 숫자로 준다. ISO 문자열도 받는다. */
  createdAt: number | string
  /** CONFIRMED가 될 때 정해진다. 그 전에는 없다. */
  pickupNumber?: number | string
  cancelReason?: CancelReason
  orderName?: string
  truckName?: string
  /** 주문한 고객에게만 온다(결제 이어 하기용). */
  customerKey?: string
  /** 결제 마감 시각(epoch ms). 주문한 고객에게만, 결제 대기에 들어간 뒤에 온다. */
  paymentDeadline?: number
}

export interface CreateOrderRequest {
  truckId: string
  items: { menuId: string; qty: number }[]
  phone?: string
}

export interface CreateOrderResponse {
  orderId: string
  status: OrderStatus
  totalAmount: number
  orderName: string
  customerKey: string
}

export type PaymentReport =
  | { result: 'success'; paymentKey: string; amount: number }
  | { result: 'fail'; code: string; message: string }

export interface MenuUpdate {
  name: string
  price: number
  stock: number
}

/** GET /api/admin/live: 이벤트로 바로 쌓는 오늘 집계. 운영자 화면이 5초마다 읽는다. */
export interface LiveCounts {
  orders: number
  confirmed: number
  cancelled: number
  revenue: number
}
export interface AdminLive {
  /** epoch ms */
  updatedAt: number
  totals: LiveCounts
  /** soldOutMenus: 품절 메뉴 이름 목록(이름이 없으면 menuId) */
  byTruck: (LiveCounts & { truckId: string; name?: string; soldOutMenus?: string[] })[]
}

export interface AdminStats {
  byTruck: { truckId: string; orders: number; revenue: number }[]
  byHour: { hour: number | string; orders: number; revenue: number }[]
}

// 서버 → 클라이언트 WebSocket 메시지
export type WsMessage =
  | {
      type: 'ORDER_STATUS'
      orderId: string
      truckId: string
      status: OrderStatus
      pickupNumber?: number | string
      cancelReason?: CancelReason
      at: string
    }
  | { type: 'NEW_ORDER'; order: Order }
  | { type: 'MENU_STOCK'; truckId: string; menuId: string; stock: number; soldOut: boolean }
