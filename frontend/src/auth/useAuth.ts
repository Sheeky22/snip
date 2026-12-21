import { createContext, useContext } from 'react'
import type { AppRole } from '../lib/workflows'

export type AuthState = {
  token: string | null
  role: AppRole | null
  userId: string | null
  signIn: (token: string) => AppRole
  signOut: () => void
}

export const AuthContext = createContext<AuthState | null>(null)

export function useAuth(): AuthState {
  const auth = useContext(AuthContext)
  if (!auth) throw new Error('useAuth must be used within AuthProvider.')
  return auth
}
