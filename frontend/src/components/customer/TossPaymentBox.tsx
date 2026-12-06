// 실제 모드 결제 UI: 토스페이먼츠 주문서형 결제(SDK v2), Redirect 방식.
// 금액은 서버가 준 totalAmount만 쓴다. StrictMode에서 effect가 두 번 돌아도 한 번만 그리도록 ref로 막는다.
import { loadTossPayments, type TossPaymentsWidgets } from '@tosspayments/tosspayments-sdk'
import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { getConfig, isTossConfigured } from '../../config'
import { won } from '../../lib/format'
import { Button, ErrorBox, Spinner } from '../ui'
import BottomBar from './BottomBar'
import PaymentCountdown from './PaymentCountdown'

interface Props {
  orderId: string
  orderName: string
  totalAmount: number
  customerKey: string
  customerEmail?: string
  deadline: number | null
}

function errorText(err: unknown): string {
  if (err && typeof err === 'object' && 'message' in err && typeof err.message === 'string' && err.message) return err.message
  return '결제창을 준비하지 못했습니다.'
}

export default function TossPaymentBox({ orderId, orderName, totalAmount, customerKey, customerEmail, deadline }: Props) {
  const [ready, setReady] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [agreed, setAgreed] = useState(true)
  const [requesting, setRequesting] = useState(false)
  const widgetsRef = useRef<TossPaymentsWidgets | null>(null)
  const destroyRef = useRef<(() => void) | null>(null)
  const started = useRef(false)
  const alive = useRef(false)
  const navigate = useNavigate()

  useEffect(() => {
    alive.current = true
    if (!started.current) {
      started.current = true
      const init = async () => {
        const { tossClientKey } = getConfig()
        if (!isTossConfigured()) return // 아래에서 '결제 설정 전' 안내를 보여 준다.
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
      // PC에서는 결제창이 iframe으로 떠서, 닫아도 failUrl로 가지 않고 USER_CANCEL로 거절된다.
      // 휴대폰(결제창이 페이지 이동)과 똑같이 취소로 처리되도록 failUrl 화면으로 직접 보낸다.
      // 그러면 서버에 PAY_PROCESS_CANCELED가 전달돼 주문이 PAYMENT_CANCELED로 정리된다.
      if (err && typeof err === 'object' && 'code' in err && err.code === 'USER_CANCEL') {
        const q = new URLSearchParams({ code: 'PAY_PROCESS_CANCELED', message: '결제창을 닫았습니다.', orderId })
        navigate(`/pay/fail?${q}`, { replace: true })
        return
      }
      setError(errorText(err))
      setRequesting(false)
    }
  }

  if (!isTossConfigured()) {
    return (
      <div className="rounded-2xl bg-amber-50 p-5 text-center ring-1 ring-amber-200">
        <div className="text-4xl">🛠️</div>
        <p className="mt-2 font-bold text-amber-900">아직 결제 설정 전이에요</p>
        <p className="mt-1 text-sm text-amber-800">
          지금은 결제를 받을 수 없습니다. 주문은 결제 대기 상태로 남아 있다가 제한 시간이 지나면 자동으로 취소됩니다.
        </p>
        <p className="mt-3 text-xs text-amber-700">
          <PaymentCountdown deadline={deadline} />
        </p>
      </div>
    )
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
      <p className="mt-3 text-center text-xs text-stone-500">
        <PaymentCountdown deadline={deadline} />
      </p>
      <BottomBar>
        <Button block className="min-h-14 text-lg shadow-lg" disabled={!ready || !agreed} loading={requesting} onClick={pay}>
          {won(totalAmount)} 결제하기
        </Button>
        {ready && !agreed && <p className="mt-1 text-center text-xs text-rose-600">필수 약관에 동의해 주세요.</p>}
      </BottomBar>
    </div>
  )
}
