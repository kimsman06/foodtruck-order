import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../AuthContext'
import { hasRole } from '../auth'
import { useCart } from '../cart'
import { isMock } from '../config'
import { useConnectionState } from '../hooks'

function navClass({ isActive }: { isActive: boolean }) {
  return `rounded-lg px-2.5 py-1.5 text-sm font-semibold ${isActive ? 'bg-brand-100 text-brand-700' : 'text-stone-600 hover:bg-stone-100'}`
}

export default function Layout() {
  const { user, signOut } = useAuth()
  const { totalQty, cart } = useCart()
  const conn = useConnectionState()
  const navigate = useNavigate()
  // 사업자 보드(3열)와 운영자 통계는 태블릿·PC에서 넓게 쓴다.
  const wide = /^\/(owner|admin)(\/|$)/.test(useLocation().pathname)
  const isOwner = hasRole(user, 'owners')
  const isAdmin = hasRole(user, 'admins')
  const isCustomer = !isOwner && !isAdmin

  return (
    <div className={`mx-auto flex min-h-dvh flex-col ${wide ? 'max-w-6xl' : 'max-w-3xl'}`}>
      <header className="sticky top-0 z-20 bg-white/95 backdrop-blur">
        <div className="flex items-center gap-2 px-4 py-3">
          <Link to={isOwner ? '/owner' : isAdmin ? '/admin' : '/'} className="mr-auto flex items-center gap-1.5 text-lg font-black text-brand-600">
            <span aria-hidden>🎪</span> 축제 푸드트럭
          </Link>
          <nav className="flex items-center gap-1">
            {isCustomer && (
              <>
                {user && (
                  <NavLink to="/me" className={navClass}>
                    내 주문
                  </NavLink>
                )}
                {cart.truckId && (
                  <NavLink to={`/t/${cart.truckId}`} className={navClass} aria-label="장바구니">
                    🛒<span className="ml-0.5 rounded-full bg-brand-500 px-1.5 text-xs text-white">{totalQty}</span>
                  </NavLink>
                )}
              </>
            )}
            {isOwner && (
              <>
                <NavLink to="/owner" end className={navClass}>
                  주문 보드
                </NavLink>
                <NavLink to="/owner/menu" className={navClass}>
                  메뉴·재고
                </NavLink>
              </>
            )}
            {isAdmin && (
              <>
                <NavLink to="/admin/live" className={navClass}>
                  실시간 현황
                </NavLink>
                <NavLink to="/admin" end className={navClass}>
                  매출 통계
                </NavLink>
              </>
            )}
            {user ? (
              <button
                className="rounded-lg px-2.5 py-1.5 text-sm text-stone-500 hover:bg-stone-100"
                onClick={async () => {
                  await signOut()
                  navigate('/')
                }}
              >
                로그아웃
              </button>
            ) : (
              <NavLink to="/login" className={navClass}>
                로그인
              </NavLink>
            )}
          </nav>
        </div>
        <div className="festa-bunting" />
        {user && conn === 'reconnecting' && (
          <p className="bg-amber-100 px-4 py-1 text-center text-xs text-amber-800">실시간 연결이 끊겨 다시 연결하는 중입니다…</p>
        )}
      </header>

      <main className="flex-1 px-4 pt-4 pb-24">
        <Outlet />
      </main>

      <footer className="px-4 pb-6 text-center text-xs text-stone-400">
        {isMock() && <span className="mr-2 rounded bg-teal-100 px-1.5 py-0.5 font-semibold text-teal-700">모의 모드</span>}
        {user && <span>{user.email}</span>}
      </footer>
    </div>
  )
}
