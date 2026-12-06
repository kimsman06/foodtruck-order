// 목록을 다시 읽은 결과와 화면의 주문을 합친다.
// 서버 목록은 최근 N건만 주므로(부하 때 잘림) 그보다 오래된 화면 주문은 지우지 않고,
// 읽는 동안 실시간 메시지나 버튼으로 바뀐 주문은 화면 값을 우선한다.
import { toMs } from '../../lib/format'
import type { Order } from '../../types'

export function mergeReloaded(
  current: Order[],
  server: Order[],
  touched: Map<string, number>,
  startedAt: number,
): Order[] {
  const local = new Map(current.map((o) => [o.orderId, o]))
  const inServer = new Set(server.map((o) => o.orderId))
  const changedSince = (id: string) => (touched.get(id) ?? 0) >= startedAt
  let oldest = -Infinity
  if (server.length) oldest = Math.min(...server.map((o) => toMs(o.createdAt)))

  const next: Order[] = []
  for (const o of server) {
    if (!changedSince(o.orderId)) next.push(o)
    else {
      // 읽는 사이에 바뀐 주문은 화면 값을 쓴다(화면에서 빠졌으면 취소된 것이므로 버린다).
      const mine = local.get(o.orderId)
      if (mine) next.push(mine)
    }
  }
  for (const o of current) {
    if (inServer.has(o.orderId)) continue
    if (changedSince(o.orderId) || toMs(o.createdAt) < oldest) next.push(o)
  }
  return next
}
