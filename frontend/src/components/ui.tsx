// 여러 화면이 함께 쓰는 작은 UI 조각. 화면별 컴포넌트는 components/<영역>/ 아래에 둔다.
import type { ButtonHTMLAttributes, ReactNode } from 'react'
import { STATUS_COLOR, STATUS_LABEL } from '../lib/format'
import type { OrderStatus } from '../types'

type Variant = 'primary' | 'secondary' | 'danger' | 'ghost'
const VARIANT: Record<Variant, string> = {
  primary: 'bg-brand-500 text-white hover:bg-brand-600 active:bg-brand-700 disabled:bg-brand-200',
  secondary: 'bg-white text-stone-800 ring-1 ring-stone-200 hover:bg-stone-50 disabled:text-stone-400',
  danger: 'bg-rose-500 text-white hover:bg-rose-600 disabled:bg-rose-200',
  ghost: 'text-stone-600 hover:bg-stone-100 disabled:text-stone-300',
}

export function Button({
  variant = 'primary',
  block,
  loading,
  className = '',
  children,
  disabled,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; block?: boolean; loading?: boolean }) {
  return (
    <button
      {...rest}
      disabled={disabled || loading}
      className={`inline-flex min-h-11 items-center justify-center gap-2 rounded-xl px-4 py-2.5 font-semibold transition disabled:cursor-not-allowed ${VARIANT[variant]} ${block ? 'w-full' : ''} ${className}`}
    >
      {loading && <Spinner small />}
      {children}
    </button>
  )
}

export function Card({ children, className = '' }: { children: ReactNode; className?: string }) {
  return <div className={`rounded-2xl bg-white p-4 shadow-sm ring-1 ring-stone-100 ${className}`}>{children}</div>
}

export function Spinner({ small }: { small?: boolean }) {
  return (
    <span
      role="status"
      aria-label="불러오는 중"
      className={`inline-block animate-spin rounded-full border-2 border-current border-t-transparent ${small ? 'h-4 w-4' : 'h-8 w-8 text-brand-500'}`}
    />
  )
}

export function PageLoading() {
  return (
    <div className="flex justify-center py-16">
      <Spinner />
    </div>
  )
}

export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="rounded-xl bg-rose-50 p-4 text-rose-800 ring-1 ring-rose-200">
      <p>{message}</p>
      {onRetry && (
        <button className="mt-2 text-sm font-semibold underline" onClick={onRetry}>
          다시 시도
        </button>
      )}
    </div>
  )
}

export function EmptyState({ icon = '🍢', title, children }: { icon?: string; title: string; children?: ReactNode }) {
  return (
    <div className="py-14 text-center text-stone-500">
      <div className="text-5xl">{icon}</div>
      <p className="mt-3 font-semibold text-stone-700">{title}</p>
      {children && <div className="mt-2 text-sm">{children}</div>}
    </div>
  )
}

export function StatusBadge({ status }: { status: OrderStatus }) {
  return <span className={`rounded-full px-2.5 py-0.5 text-xs font-bold ${STATUS_COLOR[status]}`}>{STATUS_LABEL[status]}</span>
}

export function PageTitle({ children, sub }: { children: ReactNode; sub?: ReactNode }) {
  return (
    <div className="mb-4">
      <h1 className="text-2xl font-extrabold tracking-tight">{children}</h1>
      {sub && <p className="mt-1 text-sm text-stone-500">{sub}</p>}
    </div>
  )
}

/** 모의 모드에서만 보이는 시연 조작 상자 */
export function MockPanel({ children }: { children: ReactNode }) {
  return (
    <div className="mt-6 rounded-xl border-2 border-dashed border-festa-teal/60 bg-teal-50 p-3 text-sm">
      <p className="mb-2 font-bold text-teal-800">🧪 모의 모드 시연 도구</p>
      {children}
    </div>
  )
}
