import type { ReactNode } from 'react'

const TONE = {
  brand: 'from-brand-50 to-white text-brand-700 ring-brand-100',
  pink: 'from-pink-50 to-white text-pink-700 ring-pink-100',
  teal: 'from-teal-50 to-white text-teal-700 ring-teal-100',
}

export default function StatTile({
  label,
  value,
  sub,
  icon,
  tone = 'brand',
}: {
  label: string
  value: ReactNode
  sub?: ReactNode
  icon: string
  tone?: keyof typeof TONE
}) {
  return (
    <div className={`rounded-2xl bg-gradient-to-br p-3 shadow-sm ring-1 sm:p-4 ${TONE[tone]}`}>
      <p className="flex items-center gap-1 text-xs font-semibold text-stone-500">
        <span aria-hidden>{icon}</span>
        {label}
      </p>
      <p className="mt-1 text-lg font-extrabold tracking-tight tabular-nums break-all sm:text-2xl">{value}</p>
      {sub && <p className="mt-0.5 text-xs text-stone-400">{sub}</p>}
    </div>
  )
}
