import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Link as RouterLink } from 'react-router-dom'
import { useAuth } from '../auth/useAuth'
import { Alert, Button, Field, PageHeading } from '../components/ui'
import { apiRequest } from '../lib/api'

type Workspace = {
  id: string
  name: string
  description: string
  coordinatorName: string
  coordinatorId: string
  myRole: 'coordinator' | 'member' | 'viewer'
  members: { userId: string; name: string; email: string; role: string }[]
}

type EligibleMember = {
  id: string
  name: string
  email: string
}

type SelectedMember = {
  user_id: string
  role: 'member' | 'viewer'
}


export function WorkspacePage() {
  const { role } = useAuth()
  const [workspaces, setWorkspaces] = useState<Workspace[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [showCreate, setShowCreate] = useState(false)
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [eligibleMembers, setEligibleMembers] = useState<EligibleMember[]>([])
  const [selected, setSelected] = useState<Record<string, SelectedMember>>({})
  const [loadingPeople, setLoadingPeople] = useState(false)
  const [busy, setBusy] = useState(false)
  const [manageWorkspace, setManageWorkspace] = useState<Workspace | null>(null)
  const [editName, setEditName] = useState('')
  const [editDescription, setEditDescription] = useState('')
  const [showAddPeople, setShowAddPeople] = useState(false)

  const loadWorkspaces = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      setWorkspaces(await apiRequest<Workspace[]>('/workspace/'))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not load workspaces.')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    let active = true
    apiRequest<Workspace[]>('/workspace/')
      .then((result) => {
        if (active) setWorkspaces(result)
      })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : 'Could not load workspaces.')
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => { active = false }
  }, [])

  async function openCreate() {
    setError('')
    setNotice('')
    setName('')
    setDescription('')
    setSelected({})
    setShowCreate(true)
    setLoadingPeople(true)
    try {
      setEligibleMembers(await apiRequest<EligibleMember[]>('/workspace/eligible-members'))
    } catch (reason) {
      setShowCreate(false)
      setError(reason instanceof Error ? reason.message : 'Could not load available company members.')
    } finally {
      setLoadingPeople(false)
    }
  }

  async function openManage(workspace: Workspace) {
    setError('')
    setSelected({})
    setManageWorkspace(workspace)
    setShowCreate(true)
    setEditName(workspace.name)
    setEditDescription(workspace.description)
    setLoadingPeople(true)
    try { setEligibleMembers(await apiRequest<EligibleMember[]>('/workspace/eligible-members')) }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not load company members.') }
    finally { setLoadingPeople(false) }
  }

  async function saveWorkspace(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!manageWorkspace) return
    setBusy(true)
    setError('')
    try {
      if (editName !== manageWorkspace.name || editDescription !== manageWorkspace.description) {
        await apiRequest(`/workspace/${manageWorkspace.id}`, { method: 'PATCH', body: { name: editName, description: editDescription } })
      }
      const members = Object.values(selected)
      if (members.length) await apiRequest(`/workspace/${manageWorkspace.id}/members`, { method: 'POST', body: { member: members } })
      setManageWorkspace(null)
      setNotice('Workspace updated.')
      await loadWorkspaces()
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not update workspace.') }
    finally { setBusy(false) }
  }

  async function removeMember(workspace: Workspace, userId: string) {
    if (!window.confirm('Remove this person from the workspace?')) return
    setBusy(true)
    try {
      await apiRequest(`/workspace/${workspace.id}/members/${userId}`, { method: 'DELETE' })
      await loadWorkspaces()
      setManageWorkspace((current) => current ? { ...current, members: current.members.filter((member) => member.userId !== userId) } : current)
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not remove member.') }
    finally { setBusy(false) }
  }

  async function createWorkspace(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setNotice('')
    setBusy(true)
    try {
      const response = await apiRequest<{ data?: { id?: string } }>('/workspace/create', {
        method: 'POST',
        body: { name, description, member: Object.values(selected) },
      })
      const workspaceId = response.data?.id
      if (!workspaceId) throw new Error('Workspace was created, but the server did not return its ID.')
      setNotice(`Workspace “${name}” created with ${Object.keys(selected).length} member${Object.keys(selected).length === 1 ? '' : 's'}.`)
      setShowCreate(false)
      await loadWorkspaces()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not create workspace.')
    } finally {
      setBusy(false)
    }
  }

  function toggleMember(member: EligibleMember) {
    setSelected((current) => {
      if (current[member.id]) {
        const next = { ...current }
        delete next[member.id]
        return next
      }
      return { ...current, [member.id]: { user_id: member.id, role: 'member' } }
    })
  }

  return (
    <>
      <PageHeading
        eyebrow="Your company"
        title="Workspaces"
        description={`${workspaces.length} workspace${workspaces.length === 1 ? '' : 's'} available to you.`}
        action={role === 'coordinator' ? <Button onClick={() => void openCreate()}>＋ New workspace</Button> : undefined}
      />
      {error && <div className="mb-5"><Alert>{error}</Alert></div>}
      {notice && <div className="mb-5"><Alert tone="success">{notice}</Alert></div>}
      <div className="mb-5 rounded-xl border border-indigo-100 bg-indigo-50 px-4 py-3 text-sm text-indigo-900">
        You see only the workspaces you belong to. Workspace members and viewers have different access.
      </div>
      {loading ? <p className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-500">Loading workspaces…</p> : workspaces.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-300 bg-white px-6 py-12 text-center">
          <div className="mx-auto mb-4 grid size-12 place-items-center rounded-2xl bg-indigo-50 text-2xl text-indigo-700">▦</div>
          <h2 className="font-bold text-slate-900">No workspaces yet</h2>
          <p className="mt-1 text-sm text-slate-500">Ask your coordinator to add you to a workspace.</p>
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {workspaces.map((workspace) => (
            <article key={workspace.id} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm transition hover:border-indigo-300 hover:shadow-md">
              <div className="mb-3 flex size-10 items-center justify-center rounded-xl bg-indigo-50 font-bold text-indigo-700">W</div>
              <h2 className="text-lg font-bold text-slate-950">{workspace.name}</h2>
              <p className="mt-1 min-h-10 text-sm leading-5 text-slate-600">{workspace.description || 'No description provided.'}</p>
              <div className="mt-4 border-t border-slate-100 pt-3 text-xs text-slate-500">
                Coordinated by <span className="font-semibold text-slate-700">{workspace.coordinatorName}</span>
              </div>
              <div className="mt-4 flex items-center justify-between border-t border-slate-100 pt-3">
                <span className="text-xs text-slate-500">{workspace.members.length} member{workspace.members.length === 1 ? '' : 's'}</span>
                {role === 'coordinator' && <div className="flex gap-2"><Button variant="secondary" onClick={() => void openManage(workspace)}>Manage</Button><Button variant="danger" onClick={async () => {
                  if (!window.confirm(`Delete “${workspace.name}”?`)) return
                  try { await apiRequest(`/workspace/${encodeURIComponent(workspace.id)}`, { method: 'DELETE' }); await loadWorkspaces() }
                  catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not delete workspace.') }
                }}>Delete</Button></div>}
              </div>
              <RouterLink to={`/workspaces/${workspace.id}/links`} className="mt-4 inline-flex font-semibold text-indigo-700 hover:underline">Open workspace →</RouterLink>
            </article>
          ))}
        </div>
      )}
      {showCreate && (
        <div className="fixed inset-0 z-30 grid place-items-center overflow-y-auto bg-slate-950/45 p-4" role="presentation">
          <section role="dialog" aria-modal="true" aria-labelledby="create-workspace-title" className="my-auto w-full max-w-2xl rounded-3xl bg-white p-6 shadow-2xl sm:p-8">
            <div className="mb-6 flex items-start justify-between gap-4">
              <div>
                <h2 id="create-workspace-title" className="text-xl font-extrabold text-slate-950">{manageWorkspace ? `Manage ${manageWorkspace.name}` : 'Create a workspace'}</h2>
                <p className="mt-1 text-sm text-slate-500">A workspace groups links for one team or campaign.</p>
              </div>
              {<button type="button" className="rounded-lg px-2 py-1 text-xl text-slate-400 hover:bg-slate-100" aria-label="Close create workspace dialog" onClick={() => { setShowCreate(false); setManageWorkspace(null) }}>×</button>}
            </div>
            {manageWorkspace && <form className="space-y-5" onSubmit={saveWorkspace}>
              <Field label="Workspace name" required value={editName} onChange={(event) => setEditName(event.target.value)} />
              <label className="block space-y-1.5"><span className="block text-sm font-semibold text-slate-800">Description</span><textarea className="min-h-20 w-full rounded-xl border border-slate-300 px-3 py-2" value={editDescription} onChange={(event) => setEditDescription(event.target.value)} /></label>
              <section className="rounded-2xl border border-slate-200 p-4"><h3 className="mb-2 font-bold">Current members</h3>
                {manageWorkspace.members.map((member) => <div key={member.userId} className="flex items-center justify-between border-t py-2 text-sm"><span>{member.name} <span className="text-slate-500">{member.email} · {member.role}</span></span>{member.userId !== manageWorkspace.coordinatorId && <Button type="button" variant="danger" disabled={busy} onClick={() => void removeMember(manageWorkspace, member.userId)}>Remove</Button>}</div>)}
              </section>
              <section className="rounded-2xl border border-slate-200 p-4"><div className="flex items-center justify-between"><h3 className="font-bold">Workspace members</h3><Button type="button" variant="secondary" onClick={() => setShowAddPeople((value) => !value)}>{showAddPeople ? 'Cancel' : '+ Add members'}</Button></div>{showAddPeople && <>
                {loadingPeople ? <p>Loading members…</p> : eligibleMembers.filter((person) => !manageWorkspace.members.some((member) => member.userId === person.id)).map((member) => <div key={member.id} className="flex items-center gap-3 border-t py-2"><input type="checkbox" checked={Boolean(selected[member.id])} onChange={() => toggleMember(member)} /><span className="flex-1 text-sm">{member.name} · {member.email}</span>{selected[member.id] && <select className="rounded border p-1" value={selected[member.id].role} onChange={(event) => setSelected((current) => ({ ...current, [member.id]: { ...current[member.id], role: event.target.value as SelectedMember['role'] } }))}><option value="member">Member</option><option value="viewer">Viewer</option></select>}</div>)}
                </>}
              </section>
              {error && <Alert>{error}</Alert>}<div className="flex justify-end gap-2"><Button type="button" variant="secondary" onClick={() => setManageWorkspace(null)}>Cancel</Button><Button disabled={busy}>{busy ? 'Saving…' : 'Save changes'}</Button></div>
            </form>}
            {!manageWorkspace && (
              <form className="space-y-5" onSubmit={createWorkspace}>
                <div className="grid gap-5 md:grid-cols-[1.4fr_0.9fr]">
                  <div className="space-y-4">
                    <Field label="Workspace name" required value={name} onChange={(event) => setName(event.target.value)} />
                    <label className="block space-y-1.5">
                      <span className="block text-sm font-semibold text-slate-800">Description</span>
                      <textarea className="min-h-24 w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm outline-none focus:border-indigo-600 focus:ring-4 focus:ring-indigo-100" value={description} onChange={(event) => setDescription(event.target.value)} required />
                    </label>
                  </div>
                  <div className="rounded-2xl bg-slate-50 p-4">
                    <h3 className="text-sm font-bold text-slate-900">Who can do what</h3>
                    <p className="mt-2 text-xs leading-5 text-slate-600"><strong>Coordinator</strong> creates workspaces and manages membership.</p>
                    <p className="mt-2 text-xs leading-5 text-slate-600"><strong>Member</strong> creates and manages their own links.</p>
                    <p className="mt-2 text-xs leading-5 text-slate-600"><strong>Viewer</strong> can view workspace links and stats.</p>
                  </div>
                </div>
                <section className="rounded-2xl border border-slate-200 p-4">
                  <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h3 className="font-bold text-slate-900">Add people</h3>
                      <p className="text-xs text-slate-500">Optional. Choose active people from your company.</p>
                    </div>
                    <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-600">{Object.keys(selected).length} selected</span>
                  </div>
                  {loadingPeople ? <p className="py-4 text-sm text-slate-500">Loading company members…</p> : eligibleMembers.length === 0 ? (
                    <p className="py-4 text-sm text-slate-500">No other active company members are available.</p>
                  ) : (
                    <div className="max-h-56 divide-y divide-slate-100 overflow-y-auto">
                      {eligibleMembers.map((member) => (
                        <div key={member.id} className="flex items-center gap-3 py-3">
                          <input type="checkbox" className="size-4 accent-indigo-700" checked={Boolean(selected[member.id])} onChange={() => toggleMember(member)} aria-label={`Add ${member.name}`} />
                          <div className="min-w-0 flex-1">
                            <p className="truncate text-sm font-semibold text-slate-900">{member.name}</p>
                            <p className="truncate text-xs text-slate-500">{member.email}</p>
                          </div>
                          {selected[member.id] && (
                            <select className="rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-xs" value={selected[member.id].role} aria-label={`Workspace role for ${member.name}`} onChange={(event) => setSelected((current) => ({ ...current, [member.id]: { ...current[member.id], role: event.target.value as SelectedMember['role'] } }))}>
                              <option value="member">Member</option>
                              <option value="viewer">Viewer</option>
                            </select>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                  <p className="mt-3 text-xs leading-5 text-slate-500">You are added as coordinator automatically. Company admins assign coordinator roles.</p>
                </section>
                {error && <Alert>{error}</Alert>}
                <div className="flex justify-end gap-3">
                  <Button type="button" variant="secondary" onClick={() => setShowCreate(false)}>Cancel</Button>
                  <Button type="submit" disabled={busy || loadingPeople}>{busy ? 'Creating…' : 'Create workspace'}</Button>
                </div>
              </form>
            )}
          </section>
        </div>
      )}
    </>
  )
}
