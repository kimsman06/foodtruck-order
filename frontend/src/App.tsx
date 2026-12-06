import { lazy, Suspense } from 'react'
import { BrowserRouter, Route, Routes } from 'react-router-dom'
import { AuthProvider } from './AuthContext'
import { CartProvider } from './cart'
import Layout from './components/Layout'
import RequireRole from './components/RequireRole'
import { EmptyState, PageLoading } from './components/ui'

// 고객
const TruckList = lazy(() => import('./pages/customer/TruckList'))
const TruckMenu = lazy(() => import('./pages/customer/TruckMenu'))
const Checkout = lazy(() => import('./pages/customer/Checkout'))
const PaySuccess = lazy(() => import('./pages/customer/PaySuccess'))
const PayFail = lazy(() => import('./pages/customer/PayFail'))
const OrderStatusPage = lazy(() => import('./pages/customer/OrderStatus'))
const MyOrders = lazy(() => import('./pages/customer/MyOrders'))
// 인증
const Login = lazy(() => import('./pages/auth/Login'))
const Signup = lazy(() => import('./pages/auth/Signup'))
const Confirm = lazy(() => import('./pages/auth/Confirm'))
// 사업자, 운영자
const OwnerBoard = lazy(() => import('./pages/owner/OwnerBoard'))
const OwnerMenu = lazy(() => import('./pages/owner/OwnerMenu'))
const AdminStats = lazy(() => import('./pages/admin/AdminStats'))
const AdminLive = lazy(() => import('./pages/admin/AdminLive'))

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <CartProvider>
          <Suspense fallback={<PageLoading />}>
            <Routes>
              <Route element={<Layout />}>
                <Route index element={<TruckList />} />
                <Route path="t/:truckId" element={<TruckMenu />} />
                <Route path="checkout" element={<RequireRole role="customers"><Checkout /></RequireRole>} />
                <Route path="pay/success" element={<RequireRole><PaySuccess /></RequireRole>} />
                <Route path="pay/fail" element={<RequireRole><PayFail /></RequireRole>} />
                <Route path="orders/:orderId" element={<RequireRole><OrderStatusPage /></RequireRole>} />
                <Route path="me" element={<RequireRole role="customers"><MyOrders /></RequireRole>} />

                <Route path="login" element={<Login />} />
                <Route path="signup" element={<Signup />} />
                <Route path="confirm" element={<Confirm />} />

                <Route path="owner" element={<RequireRole role="owners"><OwnerBoard /></RequireRole>} />
                <Route path="owner/menu" element={<RequireRole role="owners"><OwnerMenu /></RequireRole>} />
                <Route path="admin" element={<RequireRole role="admins"><AdminStats /></RequireRole>} />
                <Route path="admin/live" element={<RequireRole role="admins"><AdminLive /></RequireRole>} />

                <Route path="*" element={<EmptyState icon="🧭" title="페이지를 찾을 수 없습니다." />} />
              </Route>
            </Routes>
          </Suspense>
        </CartProvider>
      </AuthProvider>
    </BrowserRouter>
  )
}
