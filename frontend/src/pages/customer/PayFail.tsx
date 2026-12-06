// 토스 failUrl(또는 모의 결제 실패). 실패를 서버에 한 번 알리고, 장바구니는 남겨 다시 주문할 수 있게 한다.
import { useEffect, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../../api'
import { pendingOrder, useCart } from '../../cart'
import { useRenewCartKey } from '../../components/customer/cartKey'
import { Button, Card } from '../../components/ui'

function friendly(code: string, message: string): { title: string; detail?: string } {
  if (code === 'PAY_PROCESS_CANCELED') return { title: '결제를 취소했어요', detail: '장바구니는 그대로 남아 있어요. 언제든 다시 주문할 수 있어요.' }
  if (code === 'PAY_PROCESS_ABORTED') return { title: '결제가 중단됐어요', detail: message || undefined }
  if (code === 'REJECT_CARD_COMPANY') return { title: '카드사에서 결제를 거절했어요', detail: message || '다른 카드나 결제수단으로 다시 시도해 주세요.' }
  return { title: '결제를 완료하지 못했어요', detail: message || undefined }
}

export default function PayFail() {
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const { cart } = useCart()
  const renewKey = useRenewCartKey()
  const code = params.get('code') ?? 'UNKNOWN'
  const message = params.get('message') ?? ''
  // 첫 렌더의 값을 고정한다(아래에서 pendingOrder를 지우므로).
  const [orderId] = useState(() => params.get('orderId') ?? pendingOrder.get()?.orderId ?? null)
  const sent = useRef(false)

  useEffect(() => {
    if (!orderId || sent.current) return
    sent.current = true
    // 알리지 못해도 결제 시간이 지나면 서버가 취소한다.
    api
      .submitPayment(orderId, { result: 'fail', code, message: message || code })
      .catch(() => {})
      .finally(() => pendingOrder.clear())
  }, [orderId, code, message])

  const { title, detail } = friendly(code, message)
  const canceled = code === 'PAY_PROCESS_CANCELED'

  return (
    <Card className="py-8 text-center">
      <div className="text-5xl">{canceled ? '🙆' : '😥'}</div>
      <p className="mt-3 text-xl font-bold">{title}</p>
      {detail && <p className="mt-1 text-sm text-stone-500">{detail}</p>}
      {!canceled && code !== 'UNKNOWN' && <p className="mt-2 text-xs text-stone-400">오류 코드: {code}</p>}
      <div className="mt-6 grid gap-2">
        {cart.items.length > 0 ? (
          <Button
            block
            className="min-h-12"
            onClick={() => {
              // 같은 멱등 키로 보내면 방금 실패한 주문이 돌아오므로 키를 새로 만든다.
              renewKey()
              navigate('/checkout', { replace: true })
            }}
          >
            다시 주문하기
          </Button>
        ) : (
          <Button block className="min-h-12" onClick={() => navigate('/', { replace: true })}>
            트럭 둘러보기
          </Button>
        )}
        {orderId && (
          <Button block variant="secondary" className="min-h-12" onClick={() => navigate(`/orders/${encodeURIComponent(orderId)}`, { replace: true })}>
            주문 상태 보기
          </Button>
        )}
      </div>
    </Card>
  )
}
