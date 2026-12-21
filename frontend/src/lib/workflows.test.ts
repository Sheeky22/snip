import { describe, expect, it } from 'vitest'
import { getLandingPath, matchesCompanyDomain, memberActions, normalizeCompanyDomain } from './workflows'

describe('frontend workflow helpers', () => {
  it('routes admins separately while all other roles use workspaces', () => {
    expect(getLandingPath('admin')).toBe('/admin')
    expect(getLandingPath('coordinator')).toBe('/workspaces')
    expect(getLandingPath('member')).toBe('/workspaces')
  })

  it('normalizes company domains and checks signup email alignment', () => {
    expect(normalizeCompanyDomain('  Acme.IN ')).toBe('@acme.in')
    expect(normalizeCompanyDomain('@acme.in')).toBe('@acme.in')
    expect(matchesCompanyDomain('owner@acme.in', 'acme.in')).toBe(true)
    expect(matchesCompanyDomain('owner@gmail.com', 'acme.in')).toBe(false)
  })

  it('offers only actions that match each server invite state', () => {
    expect(memberActions('active')).toEqual(['disable'])
    expect(memberActions('disabled')).toEqual(['enable'])
    expect(memberActions('invited')).toEqual(['resend', 'revoke'])
    expect(memberActions('invite_expired')).toEqual(['invite-again'])
    expect(memberActions('invite_revoked')).toEqual(['invite-again'])
  })
})
