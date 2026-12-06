// 실제 모드 결제 UI: 토스페이먼츠 주문서형 결제(SDK v2), Redirect 방식.
// 금액은 서버가 준 totalAmount만 쓴다. StrictMode에서 effect가 두 번 돌아도 한 번만 그리도록 ref로 막는다.
import { loadTossPayments, type TossPaymentsWidgets } from '@tosspayments/tosspayments-sdk'
import { useEffect, useRef, useState } from 'react'
import { getConfig } from '../../config'
import { won } from '../../lib/format'
import { Button, ErrorBox, Spinner } from '../ui'
import BottomBar from './BottomBar'

interface Props {
  orderId: string
  orderName: string
  totalAmount: number
  customerKey: string
  customerEmail?: string
}

function errorText(err: unknown): string {
  if (err && typeof err === 'object' && 'message' in err && typeof err.message === 'string' && err.message) return err.message
  return '결제창을 준비하지 못했습니다.'
}

export default function TossPaymentBox({ orderId, orderName, totalAmount, customerKey, customerEmail }: Props) {
  const [ready, setReady] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [agreed, setAgreed] = useState(true)
  const [requesting, setRequesting] = useState(false)
  const widgetsRef = useRef<TossPaymentsWidgets | null>(null)
  const destroyRef = useRef<(() => void) | null>(null)
  const started = useRef(false)
  const alive = useRef(false)

  useEffect(() => {
    alive.current = true
    if (!started.current) {
      started.current = true
      const init = async () => {
        const { tossClientKey } = getConfig()
        if (!tossClientKey) {
          setError('결제 설정(토스 클라이언트 키)이 비어 있어 결제창을 띄울 수 없습니다. 운영자에게 알려 주세요.')
          return
        }
        try {
          const toss = await loadTossPayments(tossClientKey)
          const widgets = toss.widgets({ customerKey })
          await widgets.setAmount({ currency: 'KRW', value: totalAmount })
          const [methods, agreement] = await Promise.all([
            widgets.renderPaymentMethods({ selector: '#payment-method', variantKey: 'DEFAULT' }),
            widgets.renderAgreement({ selector: '#agreement', variantKey: 'AGREEMENT' }),
          ])
          agreement.on('agreementStatusChange', (s) => setAgreed(s.agreedRequiredTerms))
          destroyRef.current = () => {
            methods.destroy().catch(() => {})
            agreement.destroy().catch(() => {})
          }
          widgetsRef.current = widgets
          // 준비하는 사이 화면을 떠났으면 바로 치운다.
          if (!alive.current) {
            destroyRef.current()
            return
          }
          setReady(true)
        } catch (err) {
          setError(errorText(err))
        }
      }
      void init()
    }
    return () => {
      alive.current = false
      // StrictMode의 가짜 정리(곧바로 다시 붙음)에는 지우지 않고, 진짜로 떠날 때만 지운다.
      setTimeout(() => {
        if (!alive.current) destroyRef.current?.()
      }, 0)
    }
    // 주문 하나에 한 번만 그린다(부모가 orderId를 key로 주므로 값이 바뀌지 않는다).
  }, [customerKey, totalAmount])

  async function pay() {
    const widgets = widgetsRef.current
    if (!widgets) return
    setRequesting(true)
    setError(null)
    try {
      await widgets.requestPayment({
        orderId,
        orderName,
        successUrl: window.location.origin + '/pay/success',
        failUrl: window.location.origin + '/pay/fail',
        customerEmail,
      })
      // Redirect 방식이라 보통 여기까지 오지 않고 페이지가 넘어간다.
    } catch (err) {
      setError(errorText(err))
      setRequesting(false)
    }
  }

  return (
    <div>
      {!ready && !error && (
        <div className="flex flex-col items-center gap-2 py-8 text-sm text-stone-500">
          <Spinner />
          결제수단을 불러오는 중…
        </div>
      )}
      {/* 토스 위젯이 그려지는 자리. 흰 배경 위에 둔다. */}
      <div className="overflow-hidden rounded-2xl bg-white">
        <div id="payment-method" />
        <div id="agreement" />
      </div>
      {error && (
        <div className="mt-3">
          <ErrorBox message={error} />
        </div>
      )}
      <p className="mt-3 text-center text-xs text-stone-500">결제 제한 시간이 지나면 주문이 자동으로 취소됩니다.</p>
      <BottomBar>
        <Button block className="min-h-14 text-lg shadow-lg" disabled={!ready || !agreed} loading={requesting} onClick={pay}>
          {won(totalAmount)} 결제하기
        </Button>
        {ready && !agreed && <p className="mt-1 text-center text-xs text-rose-600">필수 약관에 동의해 주세요.</p>}
      </BottomBar>
    </div>
  )
}
