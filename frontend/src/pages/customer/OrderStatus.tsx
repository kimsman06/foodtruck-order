// 주문 상태와 픽업 번호. REST로 읽고 ORDER_STATUS 실시간 메시지로 갱신, 다시 연결되면 다시 읽는다.
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'
import { api } from '../../api'
import ProgressSteps from '../../components/customer/ProgressSteps'
import { Button, Card, ErrorBox, PageLoading, Spinner, StatusBadge } from '../../components/ui'
import { useOnReconnect, useRealtime } from '../../hooks'
import { cancelReasonText, dateTimeText, won } from '../../lib/format'
import type { Order } from '../../types'

const POLL_MS = 3000
const POLL_MAX = 20

const HEADLINE: Record<Order['status'], string> = {
  PENDING: '주문을 접수하고 있어요',
  AWAITING_PAYMENT: '결제를 기다리고 있어요',
  CONFIRMED: '결제가 끝났어요! 곧 조리를 시작해요',
  COOKING: '맛있게 만드는 중이에요 🔥',
  READY: '음식이 준비됐어요! 트럭으로 와 주세요',
  COMPLETED: '맛있게 드세요 😋',
  CANCELLED: '주문이 취소됐어요',
}

export default function OrderStatus() {
  const { orderId = '' } = useParams()
  const location = useLocation()
  const navigate = useNavigate()
  const justPaid = (location.state as { justPaid?: boolean } | null)?.justPaid === true

  const [order, setOrder] = useState<Order | null>(null)
  const [error, setError] = useState<string | null>(null)
  const prevStatus = useRef<Order['status'] | null>(null)

  const load = useCallback(() => {
    api
      .getOrder(orderId)
      .then((o) => {
        setOrder(o)
        setError(null)
      })
      .catch((err: unknown) => setError(err instanceof Error ? err.message : '주문을 불러오지 못했습니다.'))
  }, [orderId])

  useEffect(() => {
    load()
  }, [load])

  useRealtime((m) => {
    if (m.type !== 'ORDER_STATUS' || m.orderId !== orderId) return
    setOrder((o) =>
      o
        ? {
            ...o,
            status: m.status,
            pickupNumber: m.pickupNumber ?? o.pickupNumber,
            cancelReason: m.cancelReason ?? o.cancelReason,
          }
        : o,
    )
  })
  useOnReconnect(load)

  // 결제 확정 전에는 실시간 알림을 놓칠 수 있어 잠깐 폴링한다.
  const settling = order?.status === 'PENDING' || order?.status === 'AWAITING_PAYMENT'
  useEffect(() => {
    if (!settling) return
    let n = 0
    const t = setInterval(() => {
      if (++n > POLL_MAX) clearInterval(t)
      else load()
    }, POLL_MS)
    return () => clearInterval(t)
  }, [settling, load])

  // 픽업 가능이 되는 순간 진동으로 알린다.
  const status = order?.status ?? null
  useEffect(() => {
    if (status === 'READY' && prevStatus.current && prevStatus.current !== 'READY') {
      try {
        navigator.vibrate?.([300, 120, 300, 120, 500])
      } catch {
        // 진동을 지원하지 않는 브라우저
      }
    }
    prevStatus.current = status
  }, [status])

  if (error && !order) return <ErrorBox message={error} onRetry={load} />
  if (!order) return <PageLoading />

  const ready = order.status === 'READY'
  const cancelled = order.status === 'CANCELLED'
  const unpaid = settling
  const hasPickup = order.pickupNumber != null && !cancelled

  return (
    <div className={ready ? '-mx-4 -mt-4 min-h-[70dvh] bg-gradient-to-b from-emerald-400 via-emerald-200 to-brand-50 px-4 pt-4 transition-colors' : ''}>
      <div className="mb-3 flex items-center justify-between gap-2">
        <Link to="/me" className="text-sm text-stone-600 hover:underline">
          ‹ 내 주문
        </Link>
        <StatusBadge status={order.status} />
      </div>

      {/* 픽업 번호와 현재 상태 */}
      <Card className={`text-center ${ready ? 'shadow-xl shadow-emerald-300 ring-4 ring-emerald-500' : ''}`}>
        {order.truckName && <p className="text-sm font-semibold text-stone-500">{order.truckName}</p>}
        {hasPickup ? (
          <>
            <p className="mt-1 text-sm font-semibold text-stone-500">픽업 번호</p>
            <p
              className={`text-8xl leading-none font-black tracking-tight tabular-nums sm:text-9xl ${ready ? 'text-emerald-600' : 'text-brand-600'}`}
              aria-live="polite"
            >
              {order.pickupNumber}
            </p>
          </>
        ) : (
          !cancelled && (
            <p className="mt-2 text-sm text-stone-500">결제가 끝나면 픽업 번호가 나와요.</p>
          )
        )}
        <p className={`mt-3 text-lg font-bold ${ready ? 'text-emerald-700' : cancelled ? 'text-rose-700' : 'text-stone-800'}`}>
          {HEADLINE[order.status]}
        </p>
        {ready && (
          <p className="mt-1 text-sm text-emerald-800">
            <span aria-hidden className="mr-1 inline-block animate-bounce">🔔</span>트럭에서 픽업 번호를 보여 주세요.
          </p>
        )}
      </Card>

      {/* 단계 */}
      {!cancelled && !unpaid && (
        <Card className="mt-3">
          <ProgressSteps status={order.status} />
        </Card>
      )}

      {/* 결제 대기 */}
      {unpaid &&
        (justPaid ? (
          <Card className="mt-3 flex items-center gap-3">
            <Spinner />
            <p className="text-sm text-stone-600">결제를 확인하는 중이에요. 잠시만 기다려 주세요.</p>
          </Card>
        ) : (
          <Card className="mt-3 bg-amber-50 ring-amber-200">
            <p className="font-bold text-amber-900">결제 대기 중</p>
            <p className="mt-1 text-sm text-amber-800">아직 결제가 끝나지 않았어요. 결제 시간이 지나면 주문이 자동으로 취소됩니다.</p>
            <Button block className="mt-3 min-h-12" onClick={() => navigate(`/checkout?orderId=${encodeURIComponent(order.orderId)}`)}>
              결제 이어 하기
            </Button>
          </Card>
        ))}

      {/* 취소 */}
      {cancelled && (
        <Card className="mt-3 bg-rose-50 ring-rose-200">
          <p className="font-semibold text-rose-800">{cancelReasonText(order.cancelReason)}</p>
          <Button block variant="secondary" className="mt-3" onClick={() => navigate(`/t/${order.truckId}`)}>
            메뉴 다시 보기
          </Button>
        </Card>
      )}

      {/* 주문 항목 */}
      <Card className="mt-3">
        <p className="mb-2 text-sm font-semibold text-stone-500">주문 내역</p>
        <ul className="divide-y divide-stone-100">
          {order.items.map((it) => (
            <li key={it.menuId} className="flex items-center justify-between gap-2 py-2">
              <span>
                {it.name} <span className="text-stone-500">× {it.qty}</span>
              </span>
              <span className="tabular-nums">{won(it.unitPrice * it.qty)}</span>
            </li>
          ))}
        </ul>
        <div className="mt-2 flex items-center justify-between border-t border-stone-200 pt-2">
          <span className="font-semibold">{cancelled ? '주문 금액' : '결제 금액'}</span>
          <span className="text-xl font-extrabold tabular-nums">{won(order.totalAmount)}</span>
        </div>
        <p className="mt-2 text-xs text-stone-400">
          {dateTimeText(order.createdAt)} 주문 · {order.orderId}
        </p>
      </Card>

      {error && (
        <div className="mt-3">
          <ErrorBox message={error} onRetry={load} />
        </div>
      )}
    </div>
  )
}
