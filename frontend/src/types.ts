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

export interface OrderItem {
  menuId: string
  qty: number
  // 서버가 함께 내려주면 쓴다(계약에 명시되지 않음).
  name?: string
  price?: number
}

export interface Order {
  orderId: string
  truckId: string
  items: OrderItem[]
  totalAmount: number
  status: OrderStatus
  createdAt: string
  pickupNumber?: number | string | null
  cancelReason?: string | null
  orderName?: string
  truckName?: string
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
      pickupNumber?: number | string | null
      cancelReason?: string | null
      at: string
    }
  | { type: 'NEW_ORDER'; order: Order }
  | { type: 'MENU_STOCK'; truckId: string; menuId: string; stock: number; soldOut: boolean }
