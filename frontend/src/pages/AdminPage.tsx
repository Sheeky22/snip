import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Alert, Button, Field, PageHeading } from '../components/ui'
import { apiRequest } from '../lib/api'
import { memberActions, type MemberAction, type MemberStatus } from '../lib/workflows'
import { useAuth } from '../auth/useAuth'

type AdminMember = {
  id: string
  name: string
  email: string
  role: 'admin' | 'coordinator' | 'member' | 'viewer'
  status: MemberStatus
}

type InviteForm = {
  name: string
  email: string
  role: 'coordinator' | 'member' | 'viewer'
  invite_expiry_time: number
  note: string
}

const emptyInvite: InviteForm = {
  name: '',
  email: '',
  role: 'member',
  invite_expiry_time: 24,
  note: '',
}

const statusNames: Record<MemberStatus, string> = {
  active: 'Active',
  invited: 'Invite sent',
  invite_expired: 'Invite expired',
  invite_revoked: 'Invite revoked',
  disabled: 'Disabled',
}

const statusStyles: Record<MemberStatus, string> = {
  active: 'bg-emerald-50 text-emerald-800 ring-emerald-200',
  invited: 'bg-indigo-50 text-indigo-800 ring-indigo-200',
  invite_expired: 'bg-amber-50 text-amber-800 ring-amber-200',
  invite_revoked: 'bg-rose-50 text-rose-800 ring-rose-200',
  disabled: 'bg-slate-100 text-slate-700 ring-slate-200',
}

const actionLabels: Record<MemberAction, string> = {
  disable: 'Disable',
  enable: 'Enable',
  resend: 'Resend',
  revoke: 'Revoke',
  'invite-again': 'Invite again',
}

export function AdminPage() {
  const { userId } = useAuth()
  const [members, setMembers] = useState<AdminMember[]>([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [busyMember, setBusyMember] = useState<string | null>(null)
  const [showInvite, setShowInvite] = useState(false)
  const [invite, setInvite] = useState<InviteForm>(emptyInvite)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [resendBlocked, setResendBlocked] = useState<Record<string, boolean>>({})

  const loadMembers = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      setMembers(await apiRequest<AdminMember[]>('/members/'))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not load company members.')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    let active = true
    apiRequest<AdminMember[]>('/members/')
      .then((result) => {
        if (active) setMembers(result)
      })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : 'Could not load company members.')
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => { active = false }
  }, [])

  const counts = members.reduce<Record<MemberStatus, number>>((acc, member) => {
    acc[member.status] += 1
    return acc
  }, { active: 0, invited: 0, invite_expired: 0, invite_revoked: 0, disabled: 0 })

  async function sendInvite(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await apiRequest('/invite/', { method: 'POST', body: invite })
      setNotice(`Invitation sent to ${invite.email}.`)
      setInvite(emptyInvite)
      setShowInvite(false)
      await loadMembers()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not send invitation.')
    } finally {
      setBusy(false)
    }
  }

  async function performAction(member: AdminMember, action: MemberAction) {
    setBusyMember(member.id)
    setError('')
    setNotice('')
    try {
      if (action === 'disable' || action === 'enable') {
        await apiRequest(`/members/${encodeURIComponent(member.id)}/${action}`, { method: 'POST' })
      } else if (action === 'resend') {
        await apiRequest('/invite/resend', { method: 'POST', body: { id: member.id } })
      } else if (action === 'revoke') {
        await apiRequest('/invite/revoke', { method: 'POST', body: { id: member.id } })
      } else {
        await apiRequest('/invite/again', {
          method: 'POST',
          body: { user_id: member.id, invite_expiry_time: 24 },
        })
      }
      setNotice(`${actionLabels[action]} completed for ${member.name}.`)
      await loadMembers()
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : `Could not ${actionLabels[action].toLowerCase()} this member.`
      if (action === 'resend' && message.startsWith('Invite resend limit reached.')) {
        setResendBlocked((current) => ({ ...current, [member.id]: true }))
      }
      setError(message)
    } finally {
      setBusyMember(null)
    }
  }

  async function changeRole(member: AdminMember, role: AdminMember['role']) {
    if (role === member.role) return
    setBusyMember(member.id)
    setError('')
    setNotice('')
    try {
      await apiRequest(`/members/${encodeURIComponent(member.id)}/role`, { method: 'PATCH', body: { role } })
      setNotice(`Role updated for ${member.name}.`)
      await loadMembers()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not update this member role.')
    } finally {
      setBusyMember(null)
    }
  }

  return (
    <>
      <PageHeading
        eyebrow="Admin console"
        title="People"
        description="Manage company access, roles, and invitations."
        action={<Button onClick={() => { setError(''); setShowInvite(true) }}>＋ Invite member</Button>}
      />
      {error && <div className="mb-5"><Alert>{error}</Alert></div>}
      {notice && <div className="mb-5"><Alert tone="success">{notice}</Alert></div>}
      <div className="mb-6 grid grid-cols-2 gap-3 md:grid-cols-5">
        {(['active', 'invited', 'invite_expired', 'invite_revoked', 'disabled'] as MemberStatus[]).map((status) => (
          <div key={status} className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
            <p className="text-xs font-semibold text-slate-500">{statusNames[status]}</p>
            <p className="mt-1 text-2xl font-extrabold text-slate-950">{counts[status]}</p>
          </div>
        ))}
      </div>
      <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
          <div>
            <h2 className="font-bold text-slate-950">Company members</h2>
            <p className="mt-0.5 text-xs text-slate-500">Invite status and expiry are provided by the server.</p>
          </div>
          <Button variant="secondary" className="min-h-9 px-3 py-1.5 text-xs" onClick={() => void loadMembers()}>Refresh</Button>
        </div>
        {loading ? <p className="p-6 text-sm text-slate-500">Loading members…</p> : members.length === 0 ? (
          <p className="p-6 text-sm text-slate-500">No members found.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-left">
              <thead className="bg-slate-50 text-[11px] uppercase tracking-[0.12em] text-slate-500">
                <tr>
                  <th className="px-5 py-3 font-bold">Member</th>
                  <th className="px-5 py-3 font-bold">Role</th>
                  <th className="px-5 py-3 font-bold">Status</th>
                  <th className="px-5 py-3 text-right font-bold">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {members.map((member) => {
                  const actions = memberActions(member.status).filter((action) => !(member.role === 'admin' && action === 'disable'))
                  return (
                  <tr key={member.id} className="align-middle hover:bg-slate-50/70">
                    <td className="px-5 py-4">
                      <p className="font-semibold text-slate-900">{member.name}</p>
                      <p className="text-xs text-slate-500">{member.email}</p>
                    </td>
                    <td className="px-5 py-4">
                      <select
                        aria-label={`Company role for ${member.name}`}
                        className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-semibold capitalize text-slate-700 disabled:opacity-60"
                        value={member.role}
                        disabled={member.id === userId || member.status === 'disabled' || busyMember === member.id}
                        onChange={(event) => void changeRole(member, event.target.value as AdminMember['role'])}
                      >
                        <option value="admin">Admin</option>
                        <option value="coordinator">Coordinator</option>
                        <option value="member">Member</option>
                        <option value="viewer">Viewer</option>
                      </select>
                    </td>
                    <td className="px-5 py-4">
                      <span className={`rounded-full px-2.5 py-1 text-xs font-semibold ring-1 ring-inset ${statusStyles[member.status]}`}>{statusNames[member.status]}</span>
                    </td>
                    <td className="px-5 py-4">
                      <div className="flex justify-end gap-2">
                        {actions.map((action) => (
                          <Button
                            key={action}
                            variant={action === 'disable' || action === 'revoke' ? 'danger' : action === 'invite-again' ? 'primary' : 'secondary'}
                            className="min-h-9 px-3 py-1.5 text-xs"
                            disabled={busyMember === member.id || (action === 'resend' && resendBlocked[member.id])}
                            title={(action === 'resend' && resendBlocked[member.id]) ? 'Daily resend limit reached. Try again after the limit resets.' : undefined}
                            onClick={() => void performAction(member, action)}
                          >
                            {busyMember === member.id ? 'Working…' : actionLabels[action]}
                          </Button>
                        ))}
                      </div>
                      {resendBlocked[member.id] && <p className="mt-1 text-right text-xs text-rose-700">Daily resend limit reached. Try again after the limit resets.</p>}
                    </td>
                  </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
      <div className="mt-5 grid gap-3 md:grid-cols-3">
        <InfoCard title="Resend" text="Sends a fresh invite link while the invitation remains valid." />
        <InfoCard title="Revoke" text="Invalidates a pending invite link immediately." />
        <InfoCard title="Invite again" text="Starts a new 24-hour invitation for revoked or expired invites." />
      </div>
      {showInvite && (
        <div className="fixed inset-0 z-30 grid place-items-center overflow-y-auto bg-slate-950/45 p-4" role="presentation">
          <section role="dialog" aria-modal="true" aria-labelledby="invite-title" className="my-auto w-full max-w-lg rounded-3xl bg-white p-6 shadow-2xl sm:p-8">
            <div className="mb-6 flex items-start justify-between gap-4">
              <div>
                <h2 id="invite-title" className="text-xl font-extrabold text-slate-950">Invite a member</h2>
                <p className="mt-1 text-sm text-slate-500">They’ll receive a one-time link to set their password.</p>
              </div>
              <button type="button" className="rounded-lg px-2 py-1 text-xl text-slate-400 hover:bg-slate-100" aria-label="Close invite dialog" onClick={() => setShowInvite(false)}>×</button>
            </div>
            <form className="space-y-4" onSubmit={sendInvite}>
              <Field label="Full name" autoComplete="name" required value={invite.name} onChange={(event) => setInvite({ ...invite, name: event.target.value })} />
              <Field label="Company email" type="email" autoComplete="email" required value={invite.email} onChange={(event) => setInvite({ ...invite, email: event.target.value })} />
              <div className="grid gap-4 sm:grid-cols-2">
                <label className="block space-y-1.5">
                  <span className="block text-sm font-semibold text-slate-800">Role</span>
                  <select className="min-h-11 w-full rounded-xl border border-slate-300 bg-white px-3.5 text-sm text-slate-900 outline-none focus:border-indigo-600 focus:ring-4 focus:ring-indigo-100" value={invite.role} onChange={(event) => setInvite({ ...invite, role: event.target.value as InviteForm['role'] })}>
                    <option value="coordinator">Coordinator</option>
                    <option value="member">Member</option>
                    <option value="viewer">Viewer</option>
                  </select>
                </label>
                <label className="block space-y-1.5">
                  <span className="block text-sm font-semibold text-slate-800">Invite expiry</span>
                  <select className="min-h-11 w-full rounded-xl border border-slate-300 bg-white px-3.5 text-sm text-slate-900 outline-none focus:border-indigo-600 focus:ring-4 focus:ring-indigo-100" value={invite.invite_expiry_time} onChange={(event) => setInvite({ ...invite, invite_expiry_time: Number(event.target.value) })}>
                    <option value={24}>24 hours</option>
                    <option value={48}>48 hours</option>
                    <option value={168}>7 days</option>
                  </select>
                </label>
              </div>
              <label className="block space-y-1.5">
                <span className="block text-sm font-semibold text-slate-800">Note (optional)</span>
                <textarea className="min-h-20 w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm outline-none focus:border-indigo-600 focus:ring-4 focus:ring-indigo-100" value={invite.note} onChange={(event) => setInvite({ ...invite, note: event.target.value })} />
              </label>
              {error && <Alert>{error}</Alert>}
              <div className="flex justify-end gap-3 pt-2">
                <Button type="button" variant="secondary" onClick={() => setShowInvite(false)}>Cancel</Button>
                <Button type="submit" disabled={busy}>{busy ? 'Sending…' : 'Send invite'}</Button>
              </div>
            </form>
          </section>
        </div>
      )}
    </>
  )
}

function InfoCard({ title, text }: { title: string; text: string }) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-4">
      <h3 className="text-sm font-bold text-slate-900">{title}</h3>
      <p className="mt-1 text-xs leading-5 text-slate-600">{text}</p>
    </div>
  )
}
