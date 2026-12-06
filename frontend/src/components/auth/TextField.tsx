import { useId, type InputHTMLAttributes, type ReactNode } from 'react'

/** 라벨·도움말·오류를 갖춘 입력칸. 모바일에서 누르기 쉽게 높이를 넉넉히 둔다. */
export default function TextField({
  label,
  hint,
  error,
  className = '',
  ...rest
}: InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: ReactNode; error?: string | null }) {
  const id = useId()
  const hintId = `${id}-hint`
  const errId = `${id}-err`
  const describedBy = [hint ? hintId : null, error ? errId : null].filter(Boolean).join(' ') || undefined
  return (
    <div className="mb-4">
      <label htmlFor={id} className="mb-1.5 block text-sm font-semibold text-stone-700">
        {label}
      </label>
      <input
        id={id}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
        {...rest}
        className={`block min-h-12 w-full rounded-xl border-0 bg-stone-50 px-3.5 py-3 text-base text-stone-900 ring-1 ring-stone-200 transition placeholder:text-stone-400 focus:bg-white focus:ring-2 focus:ring-brand-400 focus:outline-none disabled:opacity-60 ${error ? 'ring-rose-300' : ''} ${className}`}
      />
      {hint && (
        <div id={hintId} className="mt-1.5 text-xs text-stone-500">
          {hint}
        </div>
      )}
      {error && (
        <p id={errId} className="mt-1.5 text-xs font-medium text-rose-600">
          {error}
        </p>
      )}
    </div>
  )
}
