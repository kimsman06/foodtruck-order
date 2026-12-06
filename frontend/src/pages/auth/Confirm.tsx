import { useEffect, useState, type FormEvent } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { auth, MOCK_CONFIRM_CODE } from '../../auth'
import AuthShell from '../../components/auth/AuthShell'
import TextField from '../../components/auth/TextField'
import { EMAIL_RE, errorMessage, safeNext, withQuery } from '../../components/auth/authUtils'
import { Button, ErrorBox, MockPanel } from '../../components/ui'
import { isMock } from '../../config'

const RESEND_COOLDOWN = 30

export default function Confirm() {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const next = safeNext(params.get('next'))
  const queryEmail = params.get('email')?.trim() ?? ''

  const [email, setEmail] = useState(queryEmail)
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState(false)
  const [cooldown, setCooldown] = useState(0)
  const [resending, setResending] = useState(false)
  const [resent, setResent] = useState(false)

  const e = email.trim()
  const loginUrl = withQuery('/login', { next, email: e })

  // 재전송 쿨다운: 1초마다 줄인다.
  useEffect(() => {
    if (cooldown <= 0) return
    const t = setTimeout(() => setCooldown((c) => c - 1), 1000)
    return () => clearTimeout(t)
  }, [cooldown])

  // 인증이 끝나면 잠깐 보여 준 뒤 로그인 화면으로 보낸다.
  useEffect(() => {
    if (!done) return
    const t = setTimeout(() => navigate(loginUrl, { replace: true }), 1800)
    return () => clearTimeout(t)
  }, [done, loginUrl, navigate])

  async function onSubmit(ev: FormEvent) {
    ev.preventDefault()
    setError(null)
    if (!EMAIL_RE.test(e)) return setError('이메일 주소를 확인해 주세요.')
    if (!/^\d{6}$/.test(code)) return setError('6자리 숫자 코드를 입력해 주세요.')
    setBusy(true)
    try {
      await auth().confirmSignUp(e, code)
      setDone(true)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  async function onResend() {
    setError(null)
    setResent(false)
    if (!EMAIL_RE.test(e)) return setError('코드를 받을 이메일 주소를 먼저 입력해 주세요.')
    setResending(true)
    try {
      await auth().resendCode(e)
      setResent(true)
      setCooldown(RESEND_COOLDOWN)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setResending(false)
    }
  }

  if (done) {
    return (
      <AuthShell icon="🎉" title="인증 완료" sub="가입이 끝났어요. 이제 로그인해 주세요.">
        <p className="mb-4 text-center text-sm text-stone-600" role="status">
          잠시 뒤 로그인 화면으로 이동합니다…
        </p>
        <Button block onClick={() => navigate(loginUrl, { replace: true })}>
          로그인하러 가기
        </Button>
      </AuthShell>
    )
  }

  return (
    <AuthShell
      icon="✉️"
      title="이메일 인증"
      sub={
        queryEmail ? (
          <>
            <b className="text-stone-700">{queryEmail}</b>로 보낸 6자리 코드를 입력해 주세요.
          </>
        ) : (
          '가입한 이메일과 메일로 받은 6자리 코드를 입력해 주세요.'
        )
      }
      footer={
        <Link to={loginUrl} className="font-semibold text-stone-500 underline-offset-2 hover:underline">
          로그인 화면으로 돌아가기
        </Link>
      }
    >
      <form onSubmit={onSubmit} noValidate>
        {!queryEmail && (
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
            onChange={(ev) => setEmail(ev.target.value)}
            required
          />
        )}
        <TextField
          label="인증 코드"
          type="text"
          name="code"
          autoComplete="one-time-code"
          inputMode="numeric"
          pattern="[0-9]*"
          maxLength={6}
          placeholder="••••••"
          value={code}
          onChange={(ev) => setCode(ev.target.value.replace(/\D/g, '').slice(0, 6))}
          className="text-center font-mono text-2xl tracking-[0.5em]"
          autoFocus={!!queryEmail}
          required
        />

        {error && (
          <div className="mb-4" role="alert">
            <ErrorBox message={error} />
          </div>
        )}

        <Button type="submit" block loading={busy} disabled={code.length !== 6}>
          인증하기
        </Button>
      </form>

      <div className="mt-4 flex flex-col items-center gap-1 text-sm">
        <Button variant="ghost" onClick={onResend} loading={resending} disabled={cooldown > 0}>
          {cooldown > 0 ? `코드 다시 받기 (${cooldown}초)` : '코드 다시 받기'}
        </Button>
        <p className="text-xs text-stone-500" aria-live="polite">
          {resent ? '새 코드를 보냈어요. 메일함(스팸함 포함)을 확인해 주세요.' : '메일이 안 왔다면 스팸함도 확인해 주세요.'}
        </p>
      </div>

      {isMock() && (
        <MockPanel>
          <p className="text-teal-900">
            모의 인증 코드는 <b className="font-mono text-base">{MOCK_CONFIRM_CODE}</b> 입니다.
          </p>
          <button type="button" className="mt-1 text-xs font-semibold text-teal-700 underline" onClick={() => setCode(MOCK_CONFIRM_CODE)}>
            코드 채우기
          </button>
        </MockPanel>
      )}
    </AuthShell>
  )
}
