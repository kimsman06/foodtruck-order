import type { ReactNode } from 'react'

/** 로그인·가입·인증 화면의 공통 틀: 가운데 정렬된 카드와 축제 머리말 */
export default function AuthShell({
  icon,
  title,
  sub,
  children,
  footer,
}: {
  icon: string
  title: string
  sub?: ReactNode
  children: ReactNode
  footer?: ReactNode
}) {
  return (
    <div className="mx-auto w-full max-w-sm pt-2">
      <div className="mb-5 text-center">
        <div
          aria-hidden
          className="mx-auto mb-3 flex h-16 w-16 items-center justify-center rounded-2xl bg-gradient-to-br from-brand-400 via-festa-pink to-festa-yellow text-3xl shadow-md"
        >
          {icon}
        </div>
        <h1 className="text-2xl font-extrabold tracking-tight">{title}</h1>
        {sub && <p className="mt-1 text-sm text-stone-500">{sub}</p>}
      </div>
      <div className="rounded-2xl bg-white p-5 shadow-sm ring-1 ring-stone-100">{children}</div>
      {footer && <div className="mt-4 text-center text-sm text-stone-600">{footer}</div>}
    </div>
  )
}
