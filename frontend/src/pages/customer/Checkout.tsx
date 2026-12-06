// 주문 확인과 결제. PLAN '결제 흐름':
// 1) POST /orders(멱등 키) → 2) AWAITING_PAYMENT가 될 때까지 기다림(실시간 + 폴링) → 3) 결제 UI(실제: 토스 위젯, 모의: 모의 카드)
// /checkout?orderId=...로 들어오면 새 주문 없이 결제 단계부터 이어 한다.
import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { ApiError, api } from '../../api'
import { useAuth } from '../../AuthContext'
import { pendingOrder, useCart } from '../../cart'
import BottomBar from '../../components/customer/BottomBar'
import { useRenewCartKey } from '../../components/customer/cartKey'
import MenuThumb from '../../components/customer/MenuThumb'
import MockPaymentBox from '../../components/customer/MockPaymentBox'
import QtyStepper from '../../components/customer/QtyStepper'
import TossPaymentBox from '../../components/customer/TossPaymentBox'
import { Button, Card, EmptyState, ErrorBox, PageLoading, PageTitle, Spinner } from '../../components/ui'
import { isMock, isTossConfigured } from '../../config'
import { useOnReconnect, useRealtime } from '../../hooks'
import { cancelReasonText, won } from '../../lib/format'
import type { CancelReason, Order, OrderItem, OrderStatus } from '../../types'

const POLL_MS = 1500
const WAIT_LIMIT_MS = 20_000
const MAX_QTY = 20

interface PayInfo {
  orderId: string
  totalAmount: number
  orderName: string
  /** 이 기기에서 만든 주문이 아니면 모른다. */
  customerKey: string | null
}

type Stage =
  | { kind: 'review' }
  | { kind: 'resuming' }
  | { kind: 'loadError'; message: string }
  | { kind: 'waiting'; info: PayInfo; since: number }
  | { kind: 'slow'; info: PayInfo }
  | { kind: 'pay'; info: PayInfo }
  | { kind: 'cancelled'; info: PayInfo; reason?: CancelReason }
  | { kind: 'paid'; info: PayInfo }
  | { kind: 'noKey'; orderId: string }

/** 주문 상태가 바뀌었을 때 다음 단계. 지켜보는 주문이 아니면 그대로 둔다. */
function next(s: Stage, orderId: string, status: OrderStatus, reason?: CancelReason): Stage {
  if (s.kind !== 'waiting' && s.kind !== 'slow' && s.kind !== 'pay') return s
  if (s.info.orderId !== orderId) return s
  switch (status) {
    case 'PENDING':
      return s
    case 'AWAITING_PAYMENT':
      return s.kind === 'pay' ? s : { kind: 'pay', info: s.info }
    case 'CANCELLED':
      return { kind: 'cancelled', info: s.info, reason }
    default:
      return { kind: 'paid', info: s.info }
  }
}

function watchedId(s: Stage): string | null {
  return s.kind === 'waiting' || s.kind === 'slow' || s.kind === 'pay' ? s.info.orderId : null
}

function orderNameOf(items: OrderItem[]): string {
  if (!items.length) return '주문'
  const total = items.reduce((n, i) => n + i.qty, 0)
  return total > items[0].qty ? `${items[0].name} 외 ${total - items[0].qty}건` : items[0].name
}

function errMessage(err: unknown, fallback: string): string {
  return err instanceof Error && err.message ? err.message : fallback
}

export default function Checkout() {
  const { user } = useAuth()
  const { cart, displayTotal, setQty, remove } = useCart()
  const renewKey = useRenewCartKey()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  // 처음 들어올 때의 값만 쓴다(주문을 만든 뒤 주소에 orderId를 넣어도 다시 읽지 않게).
  const [resumeId] = useState(() => params.get('orderId'))
  const [resumeTry, setResumeTry] = useState(0)

  const [stage, setStage] = useState<Stage>(() => (resumeId ? { kind: 'resuming' } : { kind: 'review' }))
  const [creating, setCreating] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [soldOutId, setSoldOutId] = useState<string | null>(null)
  // 결제 마감 시각(epoch ms). 주문을 다시 읽을 때마다 서버 값으로 갱신한다.
  const [deadline, setDeadline] = useState<number | null>(null)
  const noteOrder = (o: Order) => {
    if (o.paymentDeadline) setDeadline(o.paymentDeadline)
  }

  // 결제 이어 하기: 이미 있는 주문의 정보를 채운다.
  useEffect(() => {
    if (!resumeId) return
    let cancelled = false
    void (async () => {
      try {
        const order = await api.getOrder(resumeId)
        if (cancelled) return
        const p = pendingOrder.get()
        const mine = p?.orderId === resumeId ? p : null
        const info: PayInfo = {
          orderId: resumeId,
          totalAmount: order.totalAmount,
          orderName: mine?.orderName || order.orderName || orderNameOf(order.items),
          // 서버가 주문한 고객에게 customerKey를 준다(다른 탭·기기에서도 이어 할 수 있게). 없으면 이 탭의 기억.
          customerKey: order.customerKey ?? mine?.customerKey ?? null,
        }
        noteOrder(order)
        const needsPay = order.status === 'PENDING' || order.status === 'AWAITING_PAYMENT'
        if (needsPay && !info.customerKey && !isMock()) {
          setStage({ kind: 'noKey', orderId: resumeId })
          return
        }
        setStage(next({ kind: 'waiting', info, since: Date.now() }, resumeId, order.status, order.cancelReason))
      } catch (err) {
        if (!cancelled) setStage({ kind: 'loadError', message: errMessage(err, '주문을 불러오지 못했습니다.') })
      }
    })()
    return () => {
      cancelled = true
    }
  }, [resumeId, resumeTry])

  // 결제 대기가 될 때까지의 안전망 폴링(실시간 알림이 늦거나 끊겼을 때)
  const waitingId = stage.kind === 'waiting' ? stage.info.orderId : null
  const waitSince = stage.kind === 'waiting' ? stage.since : 0
  useEffect(() => {
    if (!waitingId) return
    let stopped = false
    const tick = async () => {
      if (Date.now() - waitSince > WAIT_LIMIT_MS) {
        setStage((s) => (s.kind === 'waiting' && s.info.orderId === waitingId ? { kind: 'slow', info: s.info } : s))
        return
      }
      try {
        const o = await api.getOrder(waitingId)
        if (stopped) return
        noteOrder(o)
        setStage((s) => next(s, o.orderId, o.status, o.cancelReason))
      } catch {
        // 다음 차례에 다시 읽는다.
      }
    }
    const t = setInterval(tick, POLL_MS)
    return () => {
      stopped = true
      clearInterval(t)
    }
  }, [waitingId, waitSince])

  useRealtime((m) => {
    if (m.type === 'ORDER_STATUS') setStage((s) => next(s, m.orderId, m.status, m.cancelReason))
  })

  useOnReconnect(() => {
    const id = watchedId(stage)
    if (!id) return
    api
      .getOrder(id)
      .then((o) => {
        noteOrder(o)
        setStage((s) => next(s, o.orderId, o.status, o.cancelReason))
      })
      .catch(() => {})
  })

  // 결제 단계에 들어왔는데 마감 시각을 아직 모르면(실시간 알림으로 넘어온 경우) 한 번 읽는다.
  const payingId = stage.kind === 'pay' ? stage.info.orderId : null
  useEffect(() => {
    if (!payingId || deadline) return
    api.getOrder(payingId).then(noteOrder).catch(() => {})
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [payingId])

  // 끝난 주문은 기억에서 지운다. 이미 결제된 주문이면 상태 화면으로.
  useEffect(() => {
    if (stage.kind === 'cancelled') {
      pendingOrder.clear()
      // 같은 멱등 키로 다시 보내면 취소된 주문이 돌아오므로, 다음 주문을 위해 키를 바로 바꿔 둔다.
      renewKey()
    }
    if (stage.kind === 'paid') navigate(`/orders/${stage.info.orderId}`, { replace: true })
  }, [stage, navigate, renewKey])

  async function submit() {
    if (!cart.truckId || !cart.items.length) return
    setCreating(true)
    setError(null)
    setSoldOutId(null)
    const key = cart.idempotencyKey
    try {
      const res = await api.createOrder({ truckId: cart.truckId, items: cart.items.map((i) => ({ menuId: i.menuId, qty: i.qty })) }, key)
      pendingOrder.set({
        orderId: res.orderId,
        totalAmount: res.totalAmount,
        orderName: res.orderName,
        customerKey: res.customerKey,
        idempotencyKey: key,
      })
      const info: PayInfo = { orderId: res.orderId, totalAmount: res.totalAmount, orderName: res.orderName, customerKey: res.customerKey }
      // 새로고침해도 결제 단계로 돌아오도록 주소에 남긴다.
      setParams({ orderId: res.orderId }, { replace: true })
      setStage(next({ kind: 'waiting', info, since: Date.now() }, res.orderId, res.status))
    } catch (err) {
      if (err instanceof ApiError && err.code === 'SOLD_OUT') {
        if (err.menuId) setSoldOutId(err.menuId)
        else setError(err.message)
      } else {
        setError(errMessage(err, '주문하지 못했습니다. 잠시 뒤 다시 해 주세요.'))
      }
    } finally {
      setCreating(false)
    }
  }

  /** 취소된 주문 뒤 같은 장바구니로 다시 주문한다(새 멱등 키). */
  function backToReview() {
    renewKey()
    pendingOrder.clear()
    setParams({}, { replace: true })
    setError(null)
    setStage({ kind: 'review' })
  }

  const hasCart = cart.items.length > 0

  // ---------- 결제 이어 하기 준비 ----------
  if (stage.kind === 'resuming') return <PageLoading />
  if (stage.kind === 'loadError') {
    return (
      <div>
        <PageTitle>결제</PageTitle>
        <ErrorBox message={stage.message} onRetry={() => setResumeTry((n) => n + 1)} />
      </div>
    )
  }

  // ---------- 주문 확인(장바구니) ----------
  if (stage.kind === 'review') {
    if (!hasCart) {
      return (
        <EmptyState icon="🛒" title="장바구니가 비어 있어요">
          <Link to="/" className="font-semibold text-brand-600 underline">
            트럭 둘러보기
          </Link>
        </EmptyState>
      )
    }
    // 품절 메뉴를 빼면 안내가 사라진다.
    const blocked = !!soldOutId && cart.items.some((i) => i.menuId === soldOutId)
    return (
      <div>
        <PageTitle sub={cart.truckName ?? undefined}>주문 확인</PageTitle>
        <Card className="divide-y divide-stone-100 p-0">
          {cart.items.map((it) => {
            const soldOut = it.menuId === soldOutId
            return (
              <div key={it.menuId} className={`flex gap-3 p-3 ${soldOut ? 'bg-rose-50' : ''}`}>
                <MenuThumb name={it.name} size="sm" dim={soldOut} />
                <div className="min-w-0 flex-1">
                  <div className="flex items-start gap-2">
                    <p className={`flex-1 font-semibold ${soldOut ? 'text-rose-700 line-through' : ''}`}>{it.name}</p>
                    {soldOut ? (
                      <span className="rounded-full bg-rose-500 px-2 py-0.5 text-xs font-bold text-white">품절</span>
                    ) : (
                      <span className="font-bold tabular-nums">{won(it.price * it.qty)}</span>
                    )}
                  </div>
                  <p className="text-xs text-stone-500">{won(it.price)}</p>
                  <div className="mt-2 flex items-center justify-between gap-2">
                    {soldOut ? (
                      <Button variant="danger" className="min-h-11" onClick={() => remove(it.menuId)}>
                        이 메뉴 빼기
                      </Button>
                    ) : (
                      <>
                        <QtyStepper value={it.qty} max={MAX_QTY} onChange={(v) => setQty(it.menuId, v)} label={`${it.name} 수량`} />
                        <button className="min-h-11 rounded-lg px-3 text-sm text-stone-500 hover:bg-stone-100" onClick={() => remove(it.menuId)}>
                          삭제
                        </button>
                      </>
                    )}
                  </div>
                </div>
              </div>
            )
          })}
        </Card>

        <div className="mt-3 flex justify-center">
          <Link to={`/t/${cart.truckId}`} className="min-h-11 rounded-xl px-4 py-2.5 text-sm font-semibold text-brand-700 hover:bg-brand-100">
            + 메뉴 더 담기
          </Link>
        </div>

        <Card className="mt-3">
          <div className="flex items-center justify-between">
            <span className="text-stone-600">예상 금액</span>
            <span className="text-xl font-extrabold tabular-nums">{won(displayTotal)}</span>
          </div>
          <p className="mt-1 text-xs text-stone-500">최종 결제 금액은 주문이 접수된 뒤 서버에서 확정됩니다.</p>
        </Card>

        {blocked && (
          <div className="mt-3 rounded-xl bg-rose-50 p-4 text-rose-800 ring-1 ring-rose-200">
            <p className="font-semibold">품절된 메뉴가 있어요.</p>
            <p className="text-sm">품절된 메뉴를 빼고 다시 주문해 주세요.</p>
          </div>
        )}
        {error && (
          <div className="mt-3">
            <ErrorBox message={error} />
          </div>
        )}

        <BottomBar>
          <Button block className="min-h-14 text-lg shadow-lg" loading={creating} disabled={blocked} onClick={submit}>
            결제하기
          </Button>
        </BottomBar>
      </div>
    )
  }

  // ---------- 주문 접수 뒤 ----------
  if (stage.kind === 'noKey') {
    return (
      <div>
        <PageTitle>결제 이어 하기</PageTitle>
        <Card className="text-center">
          <div className="text-4xl">📱</div>
          <p className="mt-2 font-semibold">이 기기에서는 결제를 이어 할 수 없어요.</p>
          <p className="mt-1 text-sm text-stone-500">다른 기기(또는 다른 창)에서 만든 주문입니다. 결제하지 않은 주문은 시간이 지나면 자동으로 취소되니, 다시 주문해 주세요.</p>
          <div className="mt-4 grid gap-2">
            {hasCart ? (
              <Button block onClick={backToReview}>
                장바구니로 다시 주문하기
              </Button>
            ) : (
              <Button block onClick={() => navigate('/')}>
                트럭 둘러보기
              </Button>
            )}
            <Button block variant="secondary" onClick={() => navigate(`/orders/${stage.orderId}`)}>
              주문 상태 보기
            </Button>
          </div>
        </Card>
      </div>
    )
  }

  const info = stage.info
  return (
    <div>
      <PageTitle>결제</PageTitle>
      <Card className="mb-4">
        <p className="text-sm text-stone-500">주문 내역</p>
        <p className="font-semibold">{info.orderName}</p>
        <div className="mt-2 flex items-center justify-between border-t border-stone-100 pt-2">
          <span className="text-stone-600">결제 금액</span>
          <span className="text-2xl font-black text-brand-600 tabular-nums">{won(info.totalAmount)}</span>
        </div>
      </Card>

      {stage.kind === 'waiting' && (
        <Card className="flex flex-col items-center gap-3 py-8 text-center">
          <Spinner />
          <p className="font-semibold">주문을 접수하고 재고를 확인하는 중이에요…</p>
          <p className="text-sm text-stone-500">곧 결제 화면이 열립니다.</p>
        </Card>
      )}

      {stage.kind === 'slow' && (
        <Card className="text-center">
          <div className="text-4xl">⏳</div>
          <p className="mt-2 font-semibold">결제 준비가 늦어지고 있어요.</p>
          <p className="mt-1 text-sm text-stone-500">잠시 뒤 다시 확인해 주세요. 주문은 접수되어 있습니다.</p>
          <div className="mt-4 grid gap-2">
            <Button block onClick={() => setStage({ kind: 'waiting', info, since: Date.now() })}>
              다시 확인
            </Button>
            <Button block variant="secondary" onClick={() => navigate(`/orders/${info.orderId}`)}>
              주문 상태 보기
            </Button>
          </div>
        </Card>
      )}

      {stage.kind === 'pay' &&
        // 모의 모드라도 토스 클라이언트 키(test_/live_)가 있으면(로컬 확인용) 실제 위젯을 띄운다.
        // 실제 모드에서 키가 "UNSET"이면 TossPaymentBox가 '결제 설정 전' 안내를 보여 준다.
        (isMock() && !isTossConfigured() ? (
          <MockPaymentBox key={info.orderId} orderId={info.orderId} totalAmount={info.totalAmount} deadline={deadline} />
        ) : info.customerKey ? (
          <TossPaymentBox
            key={info.orderId}
            orderId={info.orderId}
            orderName={info.orderName}
            totalAmount={info.totalAmount}
            customerKey={info.customerKey}
            customerEmail={user?.email}
            deadline={deadline}
          />
        ) : (
          <ErrorBox message="결제 정보(고객 키)가 없어 결제를 이어 할 수 없습니다. 다시 주문해 주세요." />
        ))}

      {stage.kind === 'cancelled' && (
        <Card className="text-center">
          <div className="text-4xl">😢</div>
          <p className="mt-2 font-semibold text-rose-700">{cancelReasonText(stage.reason)}</p>
          <div className="mt-4 grid gap-2">
            {hasCart ? (
              <Button block onClick={backToReview}>
                다시 주문하기
              </Button>
            ) : (
              <Button block onClick={() => navigate('/')}>
                트럭 둘러보기
              </Button>
            )}
            <Button block variant="secondary" onClick={() => navigate(`/orders/${info.orderId}`)}>
              주문 상태 보기
            </Button>
          </div>
        </Card>
      )}

      {stage.kind === 'paid' && <PageLoading />}
    </div>
  )
}
