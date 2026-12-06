// 인증 화면들이 함께 쓰는 작은 도우미.

/** 같은 사이트 경로만 허용한다. 외부 주소(//evil.com, /\evil.com)나 잘못된 값이면 null. */
export function safeNext(raw: string | null | undefined): string | null {
  if (!raw) return null
  if (!raw.startsWith('/') || raw.startsWith('//') || raw.startsWith('/\\')) return null
  return raw
}

/** 쿼리 문자열을 만든다. 빈 값은 뺀다. */
export function withQuery(path: string, params: Record<string, string | null | undefined>): string {
  const q = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v) q.set(k, v)
  const s = q.toString()
  return s ? `${path}?${s}` : path
}

export const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

/** Cognito 기본 비밀번호 정책 */
export const PASSWORD_RULES: { label: string; test: (pw: string) => boolean }[] = [
  { label: '8자 이상', test: (pw) => pw.length >= 8 },
  { label: '영문 대문자', test: (pw) => /[A-Z]/.test(pw) },
  { label: '영문 소문자', test: (pw) => /[a-z]/.test(pw) },
  { label: '숫자', test: (pw) => /\d/.test(pw) },
  { label: '특수문자', test: (pw) => /[^A-Za-z0-9\s]/.test(pw) },
]

export const passwordOk = (pw: string) => PASSWORD_RULES.every((r) => r.test(pw))

export function errorMessage(err: unknown, fallback = '잠시 뒤 다시 해 주세요.'): string {
  return err instanceof Error && err.message ? err.message : fallback
}
