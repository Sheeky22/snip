export type AppRole = 'admin' | 'coordinator' | 'member' | 'viewer'

export type MemberStatus =
  | 'active'
  | 'invited'
  | 'invite_expired'
  | 'invite_revoked'
  | 'disabled'

export type MemberAction = 'disable' | 'enable' | 'resend' | 'revoke' | 'invite-again'

export function getLandingPath(role: AppRole): string {
  return role === 'admin' ? '/admin' : '/workspaces'
}

export function normalizeCompanyDomain(value: string): string {
  return `@${value.trim().replace(/^@+/, '').toLowerCase()}`
}

export function matchesCompanyDomain(email: string, domain: string): boolean {
  return email.trim().toLowerCase().endsWith(normalizeCompanyDomain(domain))
}

export function memberActions(status: MemberStatus): MemberAction[] {
  switch (status) {
    case 'active':
      return ['disable']
    case 'disabled':
      return ['enable']
    case 'invited':
      return ['resend', 'revoke']
    case 'invite_expired':
    case 'invite_revoked':
      return ['invite-again']
  }
}

export function isAppRole(value: unknown): value is AppRole {
  return value === 'admin' || value === 'coordinator' || value === 'member' || value === 'viewer'
}
