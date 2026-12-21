import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { isAppRole, type AppRole } from '../lib/workflows'
import { AuthContext, type AuthState } from './useAuth'

function readClaims(token: string): { role: AppRole; id: string | null } | null {
  const payload = token.split('.')[1]
  if (!payload) return null

  try {
    const normalized = payload.replace(/-/g, '+').replace(/_/g, '/')
    const decoded = JSON.parse(window.atob(normalized)) as { role?: unknown; id?: unknown }
    if (!isAppRole(decoded.role)) return null
    return { role: decoded.role, id: typeof decoded.id === 'string' ? decoded.id : null }
  } catch {
    return null
  }
}

function storedAuth(): { token: string | null; role: AppRole | null; userId: string | null } {
  const token = window.sessionStorage.getItem('snip_token')
  const claims = token ? readClaims(token) : null
  if (token && !claims) window.sessionStorage.removeItem('snip_token')
  return {
    token: claims ? token : null,
    role: claims?.role ?? null,
    userId: claims?.id ?? null,
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const initial = storedAuth()
  const [token, setToken] = useState(initial.token)
  const [role, setRole] = useState(initial.role)
  const [userId, setUserId] = useState(initial.userId)

  useEffect(() => {
    function clearExpiredSession() {
      window.sessionStorage.removeItem('snip_token')
      setToken(null)
      setRole(null)
      setUserId(null)
    }
    window.addEventListener('snip:unauthorized', clearExpiredSession)
    return () => window.removeEventListener('snip:unauthorized', clearExpiredSession)
  }, [])

  const value = useMemo<AuthState>(() => ({
    token,
    role,
    userId,
    signIn: (newToken) => {
      const claims = readClaims(newToken)
      if (!claims) throw new Error('The sign-in response did not contain a valid access token.')
      window.sessionStorage.setItem('snip_token', newToken)
      setToken(newToken)
      setRole(claims.role)
      setUserId(claims.id)
      return claims.role
    },
    signOut: () => {
      window.sessionStorage.removeItem('snip_token')
      setToken(null)
      setRole(null)
      setUserId(null)
    },
  }), [token, role, userId])

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
