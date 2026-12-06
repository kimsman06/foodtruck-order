// 인증 백엔드. 실제 모드는 Cognito 사용자 풀(amazon-cognito-identity-js),
// 모의 모드는 탭마다 독립된 sessionStorage 세션을 쓴다(탭 두 개로 고객·사업자 동시 시연).
import {
  AuthenticationDetails,
  CognitoUser,
  CognitoUserAttribute,
  CognitoUserPool,
  type CognitoUserSession,
} from 'amazon-cognito-identity-js'
import { getConfig, isMock } from './config'
import type { Role } from './types'

export interface AuthUser {
  sub: string
  email: string
  groups: Role[]
  truckId: string | null
}

export class AuthError extends Error {
  code: string
  constructor(code: string, message: string) {
    super(message)
    this.code = code
  }
}

export function hasRole(user: AuthUser | null, role: Role): boolean {
  return !!user && user.groups.includes(role)
}

/** 로그인 후 기본으로 갈 화면 */
export function homeFor(user: AuthUser | null): string {
  if (hasRole(user, 'admins')) return '/admin'
  if (hasRole(user, 'owners')) return '/owner'
  return '/'
}

interface AuthBackend {
  currentUser(): Promise<AuthUser | null>
  /** 만료가 가까우면 갱신된 ID 토큰을 돌려준다. 로그인 전이면 null. */
  getIdToken(): Promise<string | null>
  signIn(email: string, password: string): Promise<AuthUser>
  signUp(email: string, password: string): Promise<void>
  confirmSignUp(email: string, code: string): Promise<void>
  resendCode(email: string): Promise<void>
  signOut(): Promise<void>
}

// ---------- JWT 해석 ----------

function decodeJwtPayload(token: string): Record<string, unknown> {
  const part = token.split('.')[1] ?? ''
  const b64 = part.replace(/-/g, '+').replace(/_/g, '/')
  const bin = atob(b64.padEnd(b64.length + ((4 - (b64.length % 4)) % 4), '='))
  const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0))
  return JSON.parse(new TextDecoder().decode(bytes)) as Record<string, unknown>
}

function userFromIdToken(token: string): AuthUser {
  const p = decodeJwtPayload(token)
  const groups = (Array.isArray(p['cognito:groups']) ? p['cognito:groups'] : []) as Role[]
  return {
    sub: String(p.sub ?? ''),
    email: String(p.email ?? ''),
    groups,
    truckId: typeof p['custom:truckId'] === 'string' ? (p['custom:truckId'] as string) : null,
  }
}

// ---------- Cognito ----------

const COGNITO_ERRORS: Record<string, string> = {
  NotAuthorizedException: '이메일 또는 비밀번호가 맞지 않습니다.',
  UserNotFoundException: '이메일 또는 비밀번호가 맞지 않습니다.',
  UserNotConfirmedException: '이메일 인증이 아직 끝나지 않았습니다.',
  UsernameExistsException: '이미 가입된 이메일입니다.',
  InvalidPasswordException: '비밀번호 규칙에 맞지 않습니다. 8자 이상, 대소문자·숫자·특수문자를 섞어 주세요.',
  InvalidParameterException: '입력값을 다시 확인해 주세요.',
  CodeMismatchException: '인증 코드가 맞지 않습니다.',
  ExpiredCodeException: '인증 코드가 만료되었습니다. 코드를 다시 받아 주세요.',
  LimitExceededException: '시도 횟수를 넘었습니다. 잠시 뒤 다시 해 주세요.',
  TooManyRequestsException: '요청이 너무 많습니다. 잠시 뒤 다시 해 주세요.',
}

function toAuthError(err: unknown): AuthError {
  const e = err as { code?: string; name?: string; message?: string }
  const code = e.code ?? e.name ?? 'UnknownError'
  return new AuthError(code, COGNITO_ERRORS[code] ?? e.message ?? '인증 중 오류가 났습니다.')
}

class CognitoBackend implements AuthBackend {
  private pool: CognitoUserPool

  constructor() {
    const cfg = getConfig()
    this.pool = new CognitoUserPool({ UserPoolId: cfg.userPoolId, ClientId: cfg.userPoolClientId })
  }

  private session(): Promise<CognitoUserSession | null> {
    const user = this.pool.getCurrentUser()
    if (!user) return Promise.resolve(null)
    // getSession은 만료된 ID 토큰을 refresh token으로 자동 갱신한다.
    return new Promise((resolve) => {
      user.getSession((err: Error | null, session: CognitoUserSession | null) => {
        resolve(err || !session?.isValid() ? null : session)
      })
    })
  }

  async currentUser() {
    const s = await this.session()
    return s ? userFromIdToken(s.getIdToken().getJwtToken()) : null
  }

  async getIdToken() {
    const s = await this.session()
    return s ? s.getIdToken().getJwtToken() : null
  }

  signIn(email: string, password: string): Promise<AuthUser> {
    const user = new CognitoUser({ Username: email, Pool: this.pool })
    const details = new AuthenticationDetails({ Username: email, Password: password })
    return new Promise((resolve, reject) => {
      user.authenticateUser(details, {
        onSuccess: (s) => resolve(userFromIdToken(s.getIdToken().getJwtToken())),
        onFailure: (err) => reject(toAuthError(err)),
        newPasswordRequired: () =>
          reject(new AuthError('NewPasswordRequired', '관리자가 만든 계정입니다. 운영자에게 비밀번호 설정을 요청해 주세요.')),
      })
    })
  }

  signUp(email: string, password: string): Promise<void> {
    const attrs = [new CognitoUserAttribute({ Name: 'email', Value: email })]
    return new Promise((resolve, reject) => {
      this.pool.signUp(email, password, attrs, [], (err) => (err ? reject(toAuthError(err)) : resolve()))
    })
  }

  confirmSignUp(email: string, code: string): Promise<void> {
    const user = new CognitoUser({ Username: email, Pool: this.pool })
    return new Promise((resolve, reject) => {
      user.confirmRegistration(code, true, (err) => (err ? reject(toAuthError(err)) : resolve()))
    })
  }

  resendCode(email: string): Promise<void> {
    const user = new CognitoUser({ Username: email, Pool: this.pool })
    return new Promise((resolve, reject) => {
      user.resendConfirmationCode((err) => (err ? reject(toAuthError(err)) : resolve()))
    })
  }

  async signOut() {
    this.pool.getCurrentUser()?.signOut()
  }
}

// ---------- 모의 인증 ----------

/** 모의 모드에서 이메일로 역할을 정한다: owner로 시작하면 사업자(truck-01), admin이면 운영자. */
export const MOCK_CONFIRM_CODE = '123456'
const MOCK_SESSION_KEY = 'ft-mock-session'
const MOCK_USERS_KEY = 'ft-mock-users'

function mockUserFor(email: string): AuthUser {
  const local = email.split('@')[0].toLowerCase()
  const sub = 'mock-' + Array.from(email).reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7).toString(16)
  if (local.startsWith('admin')) return { sub, email, groups: ['admins'], truckId: null }
  if (local.startsWith('owner')) {
    const n = local.match(/\d+/)?.[0]
    return { sub, email, groups: ['owners'], truckId: `truck-${(n ?? '1').padStart(2, '0')}` }
  }
  return { sub, email, groups: ['customers'], truckId: null }
}

function mockToken(user: AuthUser): string {
  const enc = (o: object) => btoa(unescape(encodeURIComponent(JSON.stringify(o)))).replace(/=+$/, '')
  return `${enc({ alg: 'none' })}.${enc({
    sub: user.sub,
    email: user.email,
    'cognito:groups': user.groups,
    ...(user.truckId ? { 'custom:truckId': user.truckId } : {}),
  })}.mock`
}

type MockUsers = Record<string, { password: string; confirmed: boolean }>
const readUsers = (): MockUsers => JSON.parse(localStorage.getItem(MOCK_USERS_KEY) ?? '{}')
const writeUsers = (u: MockUsers) => localStorage.setItem(MOCK_USERS_KEY, JSON.stringify(u))
const delay = (ms = 250) => new Promise((r) => setTimeout(r, ms))

class MockBackend implements AuthBackend {
  async currentUser() {
    const token = sessionStorage.getItem(MOCK_SESSION_KEY)
    return token ? userFromIdToken(token) : null
  }
  async getIdToken() {
    return sessionStorage.getItem(MOCK_SESSION_KEY)
  }
  async signIn(email: string, password: string) {
    await delay()
    const registered = readUsers()[email]
    // 가입하지 않은 이메일도 바로 로그인시킨다(시연 편의). 가입한 이메일은 비밀번호와 인증 여부를 확인한다.
    if (registered && registered.password !== password) throw new AuthError('NotAuthorizedException', COGNITO_ERRORS.NotAuthorizedException)
    if (registered && !registered.confirmed) throw new AuthError('UserNotConfirmedException', COGNITO_ERRORS.UserNotConfirmedException)
    const user = mockUserFor(email)
    sessionStorage.setItem(MOCK_SESSION_KEY, mockToken(user))
    return user
  }
  async signUp(email: string, password: string) {
    await delay()
    const users = readUsers()
    if (users[email]?.confirmed) throw new AuthError('UsernameExistsException', COGNITO_ERRORS.UsernameExistsException)
    if (password.length < 8) throw new AuthError('InvalidPasswordException', COGNITO_ERRORS.InvalidPasswordException)
    users[email] = { password, confirmed: false }
    writeUsers(users)
  }
  async confirmSignUp(email: string, code: string) {
    await delay()
    const users = readUsers()
    if (!users[email]) throw new AuthError('UserNotFoundException', '가입 정보를 찾을 수 없습니다.')
    if (code !== MOCK_CONFIRM_CODE) throw new AuthError('CodeMismatchException', COGNITO_ERRORS.CodeMismatchException)
    users[email].confirmed = true
    writeUsers(users)
  }
  async resendCode() {
    await delay()
  }
  async signOut() {
    sessionStorage.removeItem(MOCK_SESSION_KEY)
  }
}

let backend: AuthBackend | null = null
export function auth(): AuthBackend {
  backend ??= isMock() ? new MockBackend() : new CognitoBackend()
  return backend
}
