import { lazy, Suspense, type ReactNode } from 'react'
import { Navigate, Route, Routes, useLocation } from 'react-router'
import { Layout } from './components/Layout'
import { Spinner } from './components/ui'
import { useAuth } from './lib/auth'
import type { Role } from './lib/api'
import { Home } from './pages/Home'
import { Login, Register } from './pages/Auth'

// Every screen past Home loads on demand to keep first load under 3 s on 4G (NFR-PLT-USE-005).
const Assistant = lazy(() => import('./pages/Assistant'))
const Diagnose = lazy(() => import('./pages/Diagnose'))
const DiagnosisDetail = lazy(() => import('./pages/DiagnosisDetail'))
const Prices = lazy(() => import('./pages/Prices'))
const PriceDetail = lazy(() => import('./pages/PriceDetail'))
const Community = lazy(() => import('./pages/Community'))
const PostDetail = lazy(() => import('./pages/PostDetail'))
const NewPost = lazy(() => import('./pages/NewPost'))
const Dealers = lazy(() => import('./pages/Dealers'))
const DealerDetail = lazy(() => import('./pages/DealerDetail'))
const Chats = lazy(() => import('./pages/Chats'))
const Conversation = lazy(() => import('./pages/Conversation'))
const Notifications = lazy(() => import('./pages/Notifications'))
const Profile = lazy(() => import('./pages/Profile'))
const Admin = lazy(() => import('./pages/Admin'))

function RequireAuth({ children, roles }: { children: ReactNode; roles?: Role[] }) {
  const { session, ready, hasRole } = useAuth()
  const location = useLocation()
  if (!ready) return <div className="page"><Spinner /></div>
  if (!session) return <Navigate to="/login" replace state={{ from: location.pathname }} />
  if (roles && !hasRole(...roles)) return <Navigate to="/" replace />
  return <>{children}</>
}

const page = (el: ReactNode) => <Suspense fallback={<div className="page"><Spinner /></div>}>{el}</Suspense>

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />
      <Route element={<RequireAuth><Layout /></RequireAuth>}>
        <Route index element={<Home />} />
        <Route path="assistant" element={page(<Assistant />)} />
        <Route path="diagnose" element={page(<Diagnose />)} />
        <Route path="diagnose/:id" element={page(<DiagnosisDetail />)} />
        <Route path="prices" element={page(<Prices />)} />
        <Route path="prices/:crop/:market" element={page(<PriceDetail />)} />
        <Route path="community" element={page(<Community />)} />
        <Route path="community/new" element={page(<NewPost />)} />
        <Route path="community/:id" element={page(<PostDetail />)} />
        <Route path="dealers" element={page(<Dealers />)} />
        <Route path="dealers/:id" element={page(<DealerDetail />)} />
        <Route path="chats" element={page(<Chats />)} />
        <Route path="chats/:id" element={page(<Conversation />)} />
        <Route path="notifications" element={page(<Notifications />)} />
        <Route path="profile" element={page(<Profile />)} />
        <Route path="admin/*" element={<RequireAuth roles={['admin', 'moderator', 'expert']}>{page(<Admin />)}</RequireAuth>} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
