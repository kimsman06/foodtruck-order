import { PASSWORD_RULES } from './authUtils'

/** 비밀번호 규칙을 칩으로 보여 주고, 맞춘 규칙은 초록색으로 바꾼다. */
export default function PasswordRules({ password }: { password: string }) {
  return (
    <ul className="flex flex-wrap gap-1.5" aria-label="비밀번호 규칙">
      {PASSWORD_RULES.map((r) => {
        const ok = r.test(password)
        return (
          <li
            key={r.label}
            className={`rounded-full px-2 py-0.5 text-xs font-medium ring-1 ${ok ? 'bg-emerald-50 text-emerald-700 ring-emerald-200' : 'bg-white text-stone-500 ring-stone-200'}`}
          >
            <span aria-hidden>{ok ? '✓ ' : '· '}</span>
            {r.label}
            <span className="sr-only">{ok ? ' (충족)' : ' (미충족)'}</span>
          </li>
        )
      })}
    </ul>
  )
}
