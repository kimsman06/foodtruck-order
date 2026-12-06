// 결제 마감까지 남은 시간. 마감 시각은 서버가 GET /orders/{id}의 paymentDeadline(epoch ms)으로 준다.
import { useEffect, useState } from 'react'

function mmss(ms: number): string {
  const s = Math.max(0, Math.ceil(ms / 1000))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

export default function PaymentCountdown({ deadline }: { deadline: number | null }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [])
  if (!deadline) return <>결제 제한 시간이 지나면 주문이 자동으로 취소됩니다.</>
  const left = deadline - now
  return (
    <>
      {left > 0 ? '결제 제한 시간 안에 결제해 주세요.' : '결제 제한 시간이 지났습니다.'}
      <span className={`ml-1 font-semibold tabular-nums ${left < 60_000 ? 'text-rose-600' : 'text-amber-700'}`}>남은 시간 {mmss(left)}</span>
    </>
  )
}
