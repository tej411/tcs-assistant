import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { api, getDemoUser, setDemoUser } from './api'

export interface Me { key: string; name: string; department: string; grade: string; is_admin: boolean }

interface AuthState {
  me: Me | null
  loading: boolean
  login: (key: string) => Promise<void>
  logout: () => void
}

const AuthContext = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null)
  const [loading, setLoading] = useState(Boolean(getDemoUser()))

  useEffect(() => {
    if (!getDemoUser()) return
    api<Me>('/me')
      .then(setMe)
      .catch(() => setDemoUser(null))
      .finally(() => setLoading(false))
  }, [])

  const login = async (key: string) => {
    setDemoUser(key)
    try {
      setMe(await api<Me>('/me'))
    } catch (e) {
      setDemoUser(null)
      throw e
    }
  }
  const logout = () => {
    setDemoUser(null)
    setMe(null)
  }
  return <AuthContext.Provider value={{ me, loading, login, logout }}>{children}</AuthContext.Provider>
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): AuthState {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>')
  return ctx
}
