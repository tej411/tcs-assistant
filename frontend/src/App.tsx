import { NavLink, Navigate, Route, Routes } from 'react-router-dom'
import { useAuth } from './auth'
import Admin from './pages/Admin'
import Chat from './pages/Chat'
import Login from './pages/Login'
import MyRequests from './pages/MyRequests'

export default function App() {
  const { me, loading, logout } = useAuth()

  if (loading) return <div className="center muted">Loading…</div>
  if (!me) return <Login />

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <span className="logo" aria-hidden>◆</span> Request Assistant
        </div>
        <nav>
          <NavLink to="/chat">Chat</NavLink>
          <NavLink to="/requests">My Requests</NavLink>
          {/* Hidden for non-admins as a convenience only; the API enforces 403 (T19). */}
          {me.is_admin && <NavLink to="/admin">Usage &amp; Cost</NavLink>}
        </nav>
        <div className="who">
          <span>
            {me.name} <span className="muted">· {me.department} · {me.grade}</span>
          </span>
          <button className="link" onClick={logout}>Switch user</button>
        </div>
      </header>
      <main>
        <Routes>
          <Route path="/chat" element={<Chat />} />
          <Route path="/requests" element={<MyRequests />} />
          <Route path="/admin" element={<Admin />} />
          <Route path="*" element={<Navigate to="/chat" replace />} />
        </Routes>
      </main>
    </div>
  )
}
