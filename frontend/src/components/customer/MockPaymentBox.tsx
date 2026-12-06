// 모의 모드 결제 UI. 토스 위젯 대신 성공·실패를 직접 고른다.
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { mockControls } from '../../api'
import { won } from '../../lib/format'
import { MOCK_PAYMENT_TIMEOUT_MS } from '../../mock/mockServer'
import { Button, Card, MockPanel } from '../ui'

function randomKey(): string {
  return Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, '0')).join('')
}

function mmss(ms: number): string {
  const s = Math.max(0, Math.ceil(ms / 1000))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

export default function MockPaymentBox({ orderId, totalAmount }: { orderId: string; totalAmount: number }) {
  const navigate = useNavigate()
  // 결제 대기가 된 시점을 정확히 알 수 없어, 이 화면에 들어온 때부터 센다(대략).
  const [deadline] = useState(() => Date.now() + MOCK_PAYMENT_TIMEOUT_MS)
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [])

  const success = () => {
    const q = new URLSearchParams({ paymentKey: `mock_${randomKey()}`, orderId, amount: String(totalAmount) })
    navigate(`/pay/success?${q}`)
  }
  const fail = () => {
    const q = new URLSearchParams({ code: 'PAY_PROCESS_CANCELED', message: '사용자가 결제를 취소했습니다', orderId })
    navigate(`/pay/fail?${q}`)
  }

  return (
    <div>
      <Card className="border-2 border-dashed border-festa-teal/50 text-center">
        <p className="text-sm font-semibold text-teal-700">🧪 모의 결제</p>
        <p className="mt-2 text-sm text-stone-500">결제할 금액</p>
        <p className="text-4xl font-black tracking-tight text-stone-900 tabular-nums">{won(totalAmount)}</p>
        <p className="mt-3 text-xs text-stone-500">
          약 {Math.round(MOCK_PAYMENT_TIMEOUT_MS / 60000)}분 안에 결제하지 않으면 주문이 자동 취소됩니다.
          <span className="ml-1 font-semibold text-amber-700 tabular-nums">남은 시간 약 {mmss(deadline - now)}</span>
        </p>
        <div className="mt-4 grid grid-cols-2 gap-2">
          <Button variant="secondary" className="min-h-14" onClick={fail}>
            결제 실패
          </Button>
          <Button className="min-h-14 text-lg" onClick={success}>
            결제 성공
          </Button>
        </div>
      </Card>
      <MockPanel>
        <p className="mb-2 text-teal-900">결제하지 않고 기다린 경우처럼 주문을 시간 초과로 취소합니다.</p>
        <Button variant="secondary" onClick={() => mockControls.expirePayment(orderId)}>
          ⏰ 결제 시간 초과 시뮬레이션
        </Button>
      </MockPanel>
    </div>
  )
}
