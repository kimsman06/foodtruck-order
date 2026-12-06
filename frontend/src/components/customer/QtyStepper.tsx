// 손가락으로 누르기 쉬운 수량 조절 버튼
export default function QtyStepper({
  value,
  onChange,
  min = 1,
  max = 99,
  disabled,
  label = '수량',
}: {
  value: number
  onChange: (v: number) => void
  min?: number
  max?: number
  disabled?: boolean
  label?: string
}) {
  const btn =
    'flex h-11 w-11 items-center justify-center rounded-full text-xl font-bold transition active:scale-95 disabled:opacity-30 disabled:active:scale-100'
  return (
    <div className="inline-flex items-center gap-1 rounded-full bg-stone-100 p-0.5" role="group" aria-label={label}>
      <button type="button" className={`${btn} bg-white text-stone-700 shadow-sm`} disabled={disabled || value <= min} onClick={() => onChange(value - 1)} aria-label="하나 빼기">
        −
      </button>
      <span className="min-w-8 text-center text-lg font-bold tabular-nums" aria-live="polite">
        {value}
      </span>
      <button type="button" className={`${btn} bg-brand-500 text-white shadow-sm`} disabled={disabled || value >= max} onClick={() => onChange(value + 1)} aria-label="하나 더하기">
        +
      </button>
    </div>
  )
}
