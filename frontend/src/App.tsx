import { Navigate, NavLink, Outlet, Route, Routes, useNavigate } from 'react-router-dom'
import { useEffect, useState } from 'react'
import { AuthProvider } from './auth/AuthContext'
import { useAuth } from './auth/useAuth'
import { Brand, Button } from './components/ui'
import { AdminPage } from './pages/AdminPage'
import {
  ForgotPasswordPage,
  InviteAcceptPage,
  LoginPage,
  OAuthCallbackPage,
  SignupPage,
} from './pages/AuthPages'
import { WorkspacePage } from './pages/WorkspacePage'
import { SharedLinksPage } from './pages/SharedLinksPage'
import { WorkspaceLinksPage } from './pages/WorkspaceLinksPage'
import { TrashPage } from './pages/TrashPage'
import { ReportsPage } from './pages/ReportsPage'
import { NotificationsPage } from './pages/NotificationsPage'
import { apiRequest } from './lib/api'
import { getLandingPath } from './lib/workflows'

function LandingRedirect() {
  const { role } = useAuth()
  return <Navigate to={role ? getLandingPath(role) : '/login'} replace />
}

function ProtectedRoute({ requiredRole }: { requiredRole?: 'admin' }) {
  const { role } = useAuth()
  if (!role) return <Navigate to="/login" replace />
  if (requiredRole && role !== requiredRole) return <Navigate to={getLandingPath(role)} replace />
  if (!requiredRole && role === 'admin') return <Navigate to="/admin" replace />
  return <Outlet />
}

function AppLayout() {
  const { role, signOut, userId } = useAuth()
  const navigate = useNavigate()
  const [unreadCount, setUnreadCount] = useState(0)
  const navItem = 'flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-semibold transition'
  const navActive = 'bg-indigo-50 text-indigo-800'
  const navIdle = 'text-slate-600 hover:bg-slate-100 hover:text-slate-950'

  function logout() {
    signOut()
    navigate('/login', { replace: true })
  }

  useEffect(() => {
    let active = true
    const refresh = () => { void apiRequest<{ unread_count: number }>('/notifications/unread-count').then((result) => { if (active) setUnreadCount(result.unread_count) }).catch(() => undefined) }
    refresh()
    window.addEventListener('snip:notifications-updated', refresh)
    return () => { active = false; window.removeEventListener('snip:notifications-updated', refresh) }
  }, [userId])

  return (
    <div className="min-h-screen bg-slate-50 md:flex">
      <aside className="flex w-full flex-col border-b border-slate-200 bg-white p-4 md:min-h-screen md:w-60 md:border-r md:border-b-0 md:p-5">
        <div className="flex items-center justify-between">
          <Brand compact />
          <span className="rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[10px] font-bold uppercase tracking-wider text-indigo-800">{role}</span>
        </div>
        <nav className="mt-6 flex gap-2 md:flex-col">
          {role === 'admin' ? (
            <NavLink to="/admin" className={({ isActive }) => `${navItem} ${isActive ? navActive : navIdle}`}>◉ <span>People</span></NavLink>
          ) : (
            <NavLink to="/workspaces" className={({ isActive }) => `${navItem} ${isActive ? navActive : navIdle}`}>▦ <span>Workspaces</span></NavLink>
          )}
          {role !== 'admin' && <NavLink to="/shared-with-me" className={({ isActive }) => `${navItem} ${isActive ? navActive : navIdle}`}>↗ <span>Shared with me</span></NavLink>}
          {role !== 'admin' && <NavLink to="/trash" className={({ isActive }) => `${navItem} ${isActive ? navActive : navIdle}`}>▤ <span>Trash</span></NavLink>}
          {role !== 'admin' && <NavLink to="/reports" className={({ isActive }) => `${navItem} ${isActive ? navActive : navIdle}`}>▤ <span>Reports</span></NavLink>}
          <NavLink to="/notifications" className={({ isActive }) => `${navItem} ${isActive ? navActive : navIdle}`}><span>◉</span><span>Notifications</span>{unreadCount > 0 && <span className="ml-auto rounded-full bg-indigo-700 px-2 py-0.5 text-[10px] text-white">{unreadCount > 99 ? '99+' : unreadCount}</span>}</NavLink>
        </nav>
        <div className="mt-auto hidden border-t border-slate-100 pt-4 md:block">
          <p className="text-sm font-bold text-slate-800">Snip account</p>
          <p className="mt-0.5 text-xs capitalize text-slate-500">{role}</p>
          <Button variant="plain" className="mt-2 min-h-8 px-0 py-1 text-xs" onClick={logout}>Sign out</Button>
        </div>
        <div className="md:hidden">
          <Button variant="plain" className="min-h-8 px-2 py-1 text-xs" onClick={logout}>Sign out</Button>
        </div>
      </aside>
      <main className="min-w-0 flex-1 p-4 sm:p-7 lg:p-10">
        <div className="mx-auto max-w-6xl"><Outlet /></div>
      </main>
    </div>
  )
}

function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<LandingRedirect />} />
      <Route path="/login" element={<LoginPage />} />
      <Route path="/signup" element={<SignupPage />} />
      <Route path="/forgot-password" element={<ForgotPasswordPage />} />
      <Route path="/invite/accept" element={<InviteAcceptPage />} />
      <Route path="/oauth/callback" element={<OAuthCallbackPage />} />
      <Route element={<ProtectedRoute />}>
        <Route element={<AppLayout />}>
          <Route path="/workspaces" element={<WorkspacePage />} />
          <Route path="/workspaces/:workspaceId/links" element={<WorkspaceLinksPage />} />
          <Route path="/shared-with-me" element={<SharedLinksPage />} />
          <Route path="/trash" element={<TrashPage />} />
          <Route path="/reports" element={<ReportsPage />} />
          <Route path="/notifications" element={<NotificationsPage />} />
        </Route>
      </Route>
      <Route element={<ProtectedRoute requiredRole="admin" />}>
        <Route element={<AppLayout />}>
          <Route path="/admin" element={<AdminPage />} />
          <Route path="/notifications" element={<NotificationsPage />} />
        </Route>
      </Route>
      <Route path="*" element={<LandingRedirect />} />
    </Routes>
  )
}

export default function App() {
  return (
    <AuthProvider>
      <AppRoutes />
    </AuthProvider>
  )
}
