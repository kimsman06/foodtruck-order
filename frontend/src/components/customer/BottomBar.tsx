import type { ReactNode } from 'react'

/** 화면 아래에 고정되는 바. Layout의 main이 아래 여백(pb-24)을 두고 있다. */
export default function BottomBar({ children }: { children: ReactNode }) {
  return (
    <div className="fixed inset-x-0 bottom-0 z-30 pb-[env(safe-area-inset-bottom)]">
      <div className="mx-auto max-w-3xl px-4 pb-3">{children}</div>
    </div>
  )
}
