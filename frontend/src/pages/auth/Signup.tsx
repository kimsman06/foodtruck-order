import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { auth } from '../../auth'
import AuthShell from '../../components/auth/AuthShell'
import PasswordRules from '../../components/auth/PasswordRules'
import TextField from '../../components/auth/TextField'
import { EMAIL_RE, errorMessage, passwordOk, safeNext, withQuery } from '../../components/auth/authUtils'
import { Button, ErrorBox } from '../../components/ui'

export default function Signup() {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const next = safeNext(params.get('next'))

  const [email, setEmail] = useState(params.get('email') ?? '')
  const [password, setPassword] = useState('')
  const [password2, setPassword2] = useState('')
  const [touched, setTouched] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const e = email.trim()
  const emailErr = touched && !EMAIL_RE.test(e) ? '이메일 주소를 확인해 주세요.' : null
  const pwErr = touched && !passwordOk(password) ? '비밀번호 규칙을 모두 맞춰 주세요.' : null
  const pw2Err = (touched || password2.length > 0) && password2 !== password ? '비밀번호가 서로 다릅니다.' : null

  async function onSubmit(ev: FormEvent) {
    ev.preventDefault()
    setTouched(true)
    setError(null)
    if (!EMAIL_RE.test(e) || !passwordOk(password) || password !== password2) return
    setBusy(true)
    try {
      await auth().signUp(e, password)
      navigate(withQuery('/confirm', { email: e, next }))
    } catch (err) {
      setError(errorMessage(err))
      setBusy(false)
    }
  }

  return (
    <AuthShell
      icon="🎟️"
      title="회원가입"
      sub="이메일로 가입하고 인증 코드를 확인하면 바로 주문할 수 있어요."
      footer={
        <>
          이미 계정이 있나요?{' '}
          <Link to={withQuery('/login', { next })} className="font-bold text-brand-600 underline-offset-2 hover:underline">
            로그인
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
          onChange={(ev) => setEmail(ev.target.value)}
          error={emailErr}
          hint="이 주소로 6자리 인증 코드를 보내 드려요."
          required
        />
        <TextField
          label="비밀번호"
          type="password"
          name="new-password"
          autoComplete="new-password"
          value={password}
          onChange={(ev) => setPassword(ev.target.value)}
          error={pwErr}
          hint={<PasswordRules password={password} />}
          required
        />
        <TextField
          label="비밀번호 확인"
          type="password"
          name="confirm-password"
          autoComplete="new-password"
          value={password2}
          onChange={(ev) => setPassword2(ev.target.value)}
          error={pw2Err}
          required
        />

        {error && (
          <div className="mb-4" role="alert">
            <ErrorBox message={error} />
          </div>
        )}

        <Button type="submit" block loading={busy}>
          가입하고 인증 코드 받기
        </Button>
      </form>

      <p className="mt-4 rounded-xl bg-festa-yellow/15 px-3 py-2 text-xs text-stone-600">
        🚚 사업자 계정은 운영자가 따로 만들어 드립니다. 이 화면은 고객 가입용이에요.
      </p>
    </AuthShell>
  )
}
