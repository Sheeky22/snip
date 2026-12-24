import { useEffect, useState, type FormEvent } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Alert, Button, Field, PageHeading } from '../components/ui'
import { apiRequest } from '../lib/api'

type Workspace = { id: string; name: string; description: string; myRole: 'coordinator' | 'member' | 'viewer' }
type LinkItem = { link_id: string; destination_url: string; short_url: string; qr_url: string; creator_id: string; expiry_timestamp: string | null; trashed_at: string | null; can_manage: boolean; click_count: number; max_clicks_per_min: number }
type Candidate = { id: string; name: string; email: string }

export function WorkspaceLinksPage() {
  const { workspaceId = '' } = useParams()
  const [workspace, setWorkspace] = useState<Workspace | null>(null)
  const [links, setLinks] = useState<LinkItem[]>([])
  const [error, setError] = useState('')
  const [destination, setDestination] = useState('')
  const [expiresAt, setExpiresAt] = useState('')
  const [maxClicksPerMin, setMaxClicksPerMin] = useState('5000')
  const [busy, setBusy] = useState(false)
  const [editing, setEditing] = useState<LinkItem | null>(null)
  const [sharing, setSharing] = useState<LinkItem | null>(null)
  const [candidates, setCandidates] = useState<Candidate[]>([])
  const [selected, setSelected] = useState<string[]>([])
  const [shareExpiry, setShareExpiry] = useState('')
  const [qrUrls, setQrUrls] = useState<Record<string, string>>({})
  const [qrLoading, setQrLoading] = useState<Record<string, boolean>>({})

  async function reload() {
    const [workspaceData, linkData] = await Promise.all([
      apiRequest<Workspace>(`/workspace/${workspaceId}`),
      apiRequest<LinkItem[]>(`/links/workspace/${workspaceId}`),
    ])
    setWorkspace(workspaceData)
    setLinks(linkData)
  }
  useEffect(() => { reload().catch((reason: unknown) => setError(reason instanceof Error ? reason.message : 'Could not load workspace links.')) }, [workspaceId])

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError('')
    try {
      const link = await apiRequest<LinkItem>('/links', { method: 'POST', body: { workspace_id: workspaceId, destination_url: destination, max_clicks_per_min: Number(maxClicksPerMin), expires_at: expiresAt ? new Date(expiresAt).toISOString() : null } })
      setLinks((current) => [link, ...current]); setDestination(''); setExpiresAt(''); setMaxClicksPerMin('5000')
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not create link.') }
    finally { setBusy(false) }
  }
  async function saveEdit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!editing) return
    try {
      const updated = await apiRequest<LinkItem>(`/links/${editing.link_id}`, { method: 'PATCH', body: { destination_url: editing.destination_url } })
      setLinks((current) => current.map((item) => item.link_id === updated.link_id ? updated : item)); setEditing(null)
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not update link.') }
  }
  async function openShare(link: LinkItem) {
    setSharing(link); setSelected([]); setShareExpiry('')
    try { setCandidates(await apiRequest<Candidate[]>(`/links/${link.link_id}/share-candidates`)) }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not load tenant members.') }
  }
  async function submitShare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!sharing) return
    try {
      await apiRequest(`/links/${sharing.link_id}/shares`, { method: 'POST', body: { user_ids: selected, expires_at: new Date(shareExpiry).toISOString() } })
      setSharing(null)
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not share link.') }
  }
  async function trash(link: LinkItem) {
    if (!window.confirm('Move this link to Trash? It will be permanently deleted after 30 days.')) return
    try { await apiRequest(`/links/${link.link_id}/trash`, { method: 'POST' }); await reload() }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not move link to Trash.') }
  }

  async function requestQr(link: LinkItem, download = false) {
    setQrLoading((current) => ({ ...current, [link.link_id]: true }))
    try {
      const result = await apiRequest<{ url: string }>(`/links/${link.link_id}/qr-url${download ? '?download=true' : ''}`)
      if (download) {
        const anchor = document.createElement('a')
        anchor.href = result.url
        anchor.download = `snip-${link.link_id}.png`
        document.body.appendChild(anchor)
        anchor.click()
        anchor.remove()
      } else {
        setQrUrls((current) => ({ ...current, [link.link_id]: result.url }))
      }
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not load QR code.') }
    finally { setQrLoading((current) => ({ ...current, [link.link_id]: false })) }
  }

  if (!workspace) return <div>{error ? <Alert>{error}</Alert> : <p>Loading workspace…</p>}</div>
  const canCreate = workspace.myRole !== 'viewer'
  return <>
    <Link to="/workspaces" className="mb-4 inline-block font-semibold text-indigo-700">← Workspaces</Link>
    <PageHeading eyebrow="Workspace links" title={workspace.name} description={workspace.description} />
    {error && <div className="mb-4"><Alert>{error}</Alert></div>}
    {canCreate && <form onSubmit={(event) => void create(event)} className="mb-6 grid gap-3 rounded-2xl border bg-white p-4 md:grid-cols-[1fr_180px_200px_auto]">
      <Field label="Destination URL" type="url" required pattern="https?://.+" placeholder="https://example.com/page" value={destination} onChange={(event) => setDestination(event.target.value)} />
      <Field label="Optional expiry" type="datetime-local" value={expiresAt} onChange={(event) => setExpiresAt(event.target.value)} />
      <Field label="Max clicks per minute" type="number" min={1} step={1} required value={maxClicksPerMin} onChange={(event) => setMaxClicksPerMin(event.target.value)} />
      <div className="self-end"><Button disabled={busy}>{busy ? 'Creating…' : 'Create short link'}</Button></div>
    </form>}
    {links.length === 0 ? <p className="rounded-xl border bg-white p-6 text-slate-600">No links in this workspace yet.</p> : <div className="space-y-4">{links.map((link) => <article key={link.link_id} className="grid gap-4 rounded-2xl border border-slate-200 bg-white p-4 md:grid-cols-[130px_1fr_auto] md:items-center">
      <div className="mx-auto flex flex-col items-center gap-2"><button type="button" onClick={() => void requestQr(link)} aria-label="Load QR code" className="grid size-28 place-items-center overflow-hidden rounded-lg border bg-white p-2">{qrUrls[link.link_id] ? <img src={qrUrls[link.link_id]} alt={`QR code for ${link.short_url}`} className="size-full" /> : <span aria-hidden="true" className="select-none text-5xl text-slate-400 blur-sm">▦</span>}</button><Button variant="secondary" disabled={qrLoading[link.link_id]} onClick={() => void requestQr(link, true)}>{qrLoading[link.link_id] ? 'Preparing…' : 'Download QR code'}</Button></div>
      <div className="min-w-0"><div className="flex flex-wrap items-center gap-x-3 gap-y-1"><a href={link.short_url} target="_blank" rel="noreferrer" className="break-all font-bold text-indigo-700 underline">{link.short_url}</a><span className="text-xs font-medium text-slate-500">{link.click_count} {link.click_count === 1 ? 'click' : 'clicks'}</span></div><p className="mt-1 break-all text-sm text-slate-600">{link.destination_url}</p><p className="mt-1 text-xs text-slate-500">{link.expiry_timestamp ? `Expires ${new Date(link.expiry_timestamp).toLocaleString()}` : 'No expiry'} · Limit {link.max_clicks_per_min.toLocaleString()} clicks/min</p></div>
      {link.can_manage && <div className="flex flex-wrap gap-2"><Button variant="secondary" onClick={() => setEditing(link)}>Edit</Button><Button variant="secondary" onClick={() => void openShare(link)}>Share</Button><Button variant="danger" onClick={() => void trash(link)}>Trash</Button></div>}
    </article>)}</div>}
    {editing && <div className="fixed inset-0 z-40 grid place-items-center bg-slate-950/40 p-4"><form onSubmit={(event) => void saveEdit(event)} className="w-full max-w-lg space-y-4 rounded-2xl bg-white p-6"><h2 className="text-xl font-bold">Edit destination</h2><Field label="Destination URL" type="url" pattern="https?://.+" required value={editing.destination_url} onChange={(event) => setEditing({ ...editing, destination_url: event.target.value })} /><div className="flex justify-end gap-2"><Button type="button" variant="secondary" onClick={() => setEditing(null)}>Cancel</Button><Button>Save</Button></div></form></div>}
    {sharing && <div className="fixed inset-0 z-40 grid place-items-center bg-slate-950/40 p-4"><form onSubmit={(event) => void submitShare(event)} className="w-full max-w-lg space-y-4 rounded-2xl bg-white p-6"><h2 className="text-xl font-bold">Share with view access</h2><p className="text-sm text-slate-600">Choose active tenant members outside this workspace.</p><div className="max-h-60 space-y-2 overflow-auto">{candidates.map((person) => <label key={person.id} className="flex gap-3 rounded-lg border p-3 text-sm"><input type="checkbox" checked={selected.includes(person.id)} onChange={(event) => setSelected((ids) => event.target.checked ? [...ids, person.id] : ids.filter((id) => id !== person.id))} />{person.name} · {person.email}</label>)}</div><Field label="Access expires" type="datetime-local" required value={shareExpiry} onChange={(event) => setShareExpiry(event.target.value)} /><div className="flex justify-end gap-2"><Button type="button" variant="secondary" onClick={() => setSharing(null)}>Cancel</Button><Button disabled={!selected.length}>Share</Button></div></form></div>}
  </>
}
