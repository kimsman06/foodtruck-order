import { useState, type FormEvent } from 'react'
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom'
import { useAuth } from '../../AuthContext'
import { AuthError, homeFor } from '../../auth'
import AuthShell from '../../components/auth/AuthShell'
import TextField from '../../components/auth/TextField'
import { errorMessage, safeNext, withQuery } from '../../components/auth/authUtils'
import { Button, ErrorBox, MockPanel, PageLoading } from '../../components/ui'
import { isMock } from '../../config'

const DEMO_ACCOUNTS = [
  { email: 'customer@demo.kr', label: '고객', icon: '🙋', desc: '트럭을 골라 주문하고 결제·픽업 알림을 받습니다.' },
  { email: 'owner1@demo.kr', label: '사업자', icon: '👩‍🍳', desc: 'truck-01 사장님. 주문 보드와 메뉴·재고를 관리합니다.' },
  { email: 'admin@demo.kr', label: '운영자', icon: '📊', desc: '축제 운영본부. 트럭별·시간대별 매출 통계를 봅니다.' },
]

export default function Login() {
  const { user, loading, signIn } = useAuth()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const next = safeNext(params.get('next'))

  const [email, setEmail] = useState(params.get('email') ?? '')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState<string | null>(null) // 'form' 또는 빠른 로그인 이메일
  const [error, setError] = useState<AuthError | Error | null>(null)

  if (loading) return <PageLoading />
  // 이미 로그인했거나 방금 로그인에 성공했으면 바로 보낸다.
  if (user) return <Navigate to={next ?? homeFor(user)} replace />

  async function doSignIn(e: string, pw: string, source: string) {
    setError(null)
    setBusy(source)
    try {
      // 성공하면 user가 채워져 위의 <Navigate replace>가 next 또는 역할별 첫 화면으로 보낸다.
      await signIn(e, pw)
    } catch (err) {
      setError(err instanceof Error ? err : new Error(errorMessage(err)))
      setBusy(null)
    }
  }

  function onSubmit(ev: FormEvent) {
    ev.preventDefault()
    const e = email.trim()
    if (!e || !password) {
      setError(new Error('이메일과 비밀번호를 입력해 주세요.'))
      return
    }
    void doSignIn(e, password, 'form')
  }

  const notConfirmed = error instanceof AuthError && error.code === 'UserNotConfirmedException'

  return (
    <AuthShell
      icon="🎪"
      title="로그인"
      sub="축제 푸드트럭에 오신 걸 환영해요!"
      footer={
        <>
          처음이신가요?{' '}
          <Link to={withQuery('/signup', { next })} className="font-bold text-brand-600 underline-offset-2 hover:underline">
            회원가입
          </Link>
        </>
      }
    >
      <form onSubmit={onSubmit} noValidate>
        <TextField
          label="이메일"
          type="email"
          name="email"
          autoComplete="email"
          inputMode="email"
          autoCapitalize="none"
          spellCheck={false}
          placeholder="you@example.com"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          required
        />
        <TextField
          label="비밀번호"
          type="password"
          name="password"
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          required
        />

        {error && (
          <div className="mb-4" role="alert">
            <ErrorBox message={error.message} />
            {notConfirmed && (
              <Button
                type="button"
                variant="secondary"
                block
                className="mt-2"
                onClick={() => navigate(withQuery('/confirm', { email: email.trim(), next }))}
              >
                ✉️ 이메일 인증하러 가기
              </Button>
            )}
          </div>
        )}

        <Button type="submit" block loading={busy === 'form'} disabled={busy !== null}>
          로그인
        </Button>
      </form>

      {isMock() && (
        <MockPanel>
          <p className="mb-2 text-xs text-teal-900">가입하지 않은 이메일은 아무 비밀번호로나 로그인됩니다.</p>
          <div className="space-y-2">
            {DEMO_ACCOUNTS.map((a) => (
              <button
                key={a.email}
                type="button"
                disabled={busy !== null}
                onClick={() => void doSignIn(a.email, 'Demo1234!', a.email)}
                className="flex min-h-12 w-full items-center gap-3 rounded-xl bg-white px-3 py-2 text-left ring-1 ring-teal-200 transition hover:bg-teal-50 disabled:opacity-60"
              >
                <span aria-hidden className="text-2xl">
                  {a.icon}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block font-bold text-stone-800">
                    {a.label}로 로그인 <span className="font-normal text-stone-400">· {a.email}</span>
                  </span>
                  <span className="block text-xs text-stone-500">{a.desc}</span>
                </span>
                {busy === a.email && <span className="text-xs text-teal-700">…</span>}
              </button>
            ))}
          </div>
        </MockPanel>
      )}
    </AuthShell>
  )
}
