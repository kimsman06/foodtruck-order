import type { ReactNode } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { useAuth } from '../AuthContext'
import { hasRole } from '../auth'
import type { Role } from '../types'
import { EmptyState, PageLoading } from './ui'

/** 로그인이 필요하면 /login?next=...으로 보내고, 역할이 맞지 않으면 안내를 보여 준다. */
export default function RequireRole({ role, children }: { role?: Role; children: ReactNode }) {
  const { user, loading } = useAuth()
  const location = useLocation()
  if (loading) return <PageLoading />
  if (!user) {
    const next = encodeURIComponent(location.pathname + location.search)
    return <Navigate to={`/login?next=${next}`} replace />
  }
  if (role && !hasRole(user, role)) {
    return <EmptyState icon="🔒" title="이 화면을 볼 권한이 없습니다." />
  }
  return <>{children}</>
}
