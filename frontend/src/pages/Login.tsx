import { useEffect, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../auth'
import type { DemoUser } from '../types'

// DEMO login: picks one of the synthetic users. In production this is replaced by SSO (e.g. Entra ID).
export default function Login() {
  const { login } = useAuth()
  const [users, setUsers] = useState<DemoUser[]>([])
  const [error, setError] = useState('')

  useEffect(() => {
    api<DemoUser[]>('/demo/users')
      .then(setUsers)
      .catch(() => setError('Cannot reach the backend. Is it running on http://localhost:8000?'))
  }, [])

  return (
    <div className="login">
      <h1>Request Assistant</h1>
      <p className="muted">Demo sign-in: choose a synthetic employee. All data is fictional.</p>
      {error && <p className="error">{error}</p>}
      <div className="user-grid">
        {users.map((u) => (
          <button key={u.key} className="user-card" onClick={() => login(u.key).catch((e) => setError(e.message))}>
            <strong>{u.name}</strong>
            <span>{u.title}</span>
            <span className="muted">
              {u.department} · {u.grade} · {u.key}
              {u.is_admin && <span className="badge admin">admin</span>}
            </span>
          </button>
        ))}
      </div>
    </div>
  )
}
