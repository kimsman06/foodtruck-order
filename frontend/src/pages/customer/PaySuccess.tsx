// 토스 successUrl(또는 모의 결제 성공). 쿼리의 paymentKey·orderId·amount를 서버에 한 번만 알린다.
// 실제 승인과 금액 검증은 서버(Saga)가 한다.
import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { ApiError, api } from '../../api'
import { pendingOrder, useCart } from '../../cart'
import { Button, Card, ErrorBox, Spinner } from '../../components/ui'

export default function PaySuccess() {
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const { clear } = useCart()
  const paymentKey = params.get('paymentKey') ?? ''
  const orderId = params.get('orderId') ?? ''
  const amount = Number(params.get('amount'))
  const valid = !!paymentKey && !!orderId && Number.isFinite(amount) && amount > 0

  const [error, setError] = useState<string | null>(null)
  const [sending, setSending] = useState(false)
  const sent = useRef(false)

  const submit = useCallback(async () => {
    setSending(true)
    setError(null)
    try {
      await api.submitPayment(orderId, { result: 'success', paymentKey, amount })
    } catch (err) {
      // 409는 이미 처리된 결제다. 상태 화면에서 실제 상태를 보여 준다.
      if (!(err instanceof ApiError && err.status === 409)) {
        setError(err instanceof Error ? err.message : '결제 결과를 전달하지 못했습니다.')
        setSending(false)
        return
      }
    }
    clear()
    pendingOrder.clear()
    navigate(`/orders/${encodeURIComponent(orderId)}`, { replace: true, state: { justPaid: true } })
  }, [orderId, paymentKey, amount, clear, navigate])

  useEffect(() => {
    if (!valid || sent.current) return
    sent.current = true
    void submit()
  }, [valid, submit])

  if (!valid) {
    return (
      <Card className="text-center">
        <div className="text-4xl">🤔</div>
        <p className="mt-2 font-semibold">결제 결과 정보가 올바르지 않아요.</p>
        <div className="mt-4 grid gap-2">
          {orderId && (
            <Button block onClick={() => navigate(`/orders/${encodeURIComponent(orderId)}`, { replace: true })}>
              주문 상태 보기
            </Button>
          )}
          <Button block variant="secondary" onClick={() => navigate('/me', { replace: true })}>
            내 주문 보기
          </Button>
        </div>
      </Card>
    )
  }

  return (
    <Card className="flex flex-col items-center gap-3 py-10 text-center">
      {error ? (
        <div className="w-full text-left">
          <ErrorBox message={error} onRetry={sending ? undefined : () => void submit()} />
          <Button block variant="secondary" className="mt-3" onClick={() => navigate(`/orders/${encodeURIComponent(orderId)}`, { replace: true })}>
            주문 상태 보기
          </Button>
        </div>
      ) : (
        <>
          <Spinner />
          <p className="text-lg font-bold">결제를 확인하고 있어요…</p>
          <p className="text-sm text-stone-500">창을 닫지 말고 잠시만 기다려 주세요.</p>
        </>
      )}
    </Card>
  )
}
