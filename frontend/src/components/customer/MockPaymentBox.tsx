// 모의 모드 결제 UI. 토스 위젯 대신 성공·실패를 직접 고른다.
import { useNavigate } from 'react-router-dom'
import { mockControls } from '../../api'
import { won } from '../../lib/format'
import { Button, Card, MockPanel } from '../ui'
import PaymentCountdown from './PaymentCountdown'

function randomKey(): string {
  return Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, '0')).join('')
}

export default function MockPaymentBox({ orderId, totalAmount, deadline }: { orderId: string; totalAmount: number; deadline: number | null }) {
  const navigate = useNavigate()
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
          <PaymentCountdown deadline={deadline} />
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
