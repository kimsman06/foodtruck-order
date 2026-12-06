import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { auth, type AuthUser } from './auth'
import { realtime } from './ws'

interface AuthState {
  user: AuthUser | null
  /** 시작할 때 세션을 읽는 중 */
  loading: boolean
  signIn(email: string, password: string): Promise<AuthUser>
  signOut(): Promise<void>
}

const Ctx = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    auth()
      .currentUser()
      .then(setUser)
      .finally(() => setLoading(false))
  }, [])

  // 로그인 상태에 맞춰 실시간 연결을 켜고 끈다.
  useEffect(() => {
    if (user) realtime.start(user)
    else realtime.stop()
  }, [user])

  const signIn = useCallback(async (email: string, password: string) => {
    const u = await auth().signIn(email, password)
    setUser(u)
    return u
  }, [])

  const signOut = useCallback(async () => {
    await auth().signOut()
    setUser(null)
  }, [])

  const value = useMemo(() => ({ user, loading, signIn, signOut }), [user, loading, signIn, signOut])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useAuth(): AuthState {
  const v = useContext(Ctx)
  if (!v) throw new Error('AuthProvider 안에서만 쓸 수 있습니다.')
  return v
}
