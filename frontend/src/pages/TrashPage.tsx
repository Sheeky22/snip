import { useEffect, useState } from 'react'
import { Alert, Button, PageHeading } from '../components/ui'
import { apiRequest } from '../lib/api'

type TrashedLink = {
  link_id: string
  destination_url: string
  short_url: string
  workspace_name: string
  trashed_at: string
  erase_at: string
  click_count: number
}

export function TrashPage() {
  const [links, setLinks] = useState<TrashedLink[]>([])
  const [loading, setLoading] = useState(true)
  const [busyLink, setBusyLink] = useState<string | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    apiRequest<TrashedLink[]>('/links/trash')
      .then(setLinks)
      .catch((reason: unknown) => setError(reason instanceof Error ? reason.message : 'Could not load Trash.'))
      .finally(() => setLoading(false))
  }, [])

  async function restore(link: TrashedLink) {
    setBusyLink(link.link_id)
    setError('')
    try {
      await apiRequest(`/links/${link.link_id}/restore`, { method: 'POST' })
      setLinks((current) => current.filter((item) => item.link_id !== link.link_id))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not restore link.')
    } finally {
      setBusyLink(null)
    }
  }

  return <>
    <PageHeading title="Trash" description="Trashed links are permanently deleted 30 days after they are moved here. Restore a link before then to keep it." />
    {error && <div className="mb-4"><Alert>{error}</Alert></div>}
    {loading ? <p className="rounded-xl border bg-white p-5 text-sm text-slate-600">Loading Trash…</p> : links.length === 0 ? (
      <p className="rounded-xl border bg-white p-5 text-sm text-slate-600">Trash is empty.</p>
    ) : <div className="space-y-3">{links.map((link) => <article key={link.link_id} className="flex flex-col gap-4 rounded-xl border border-slate-200 bg-white p-4 sm:flex-row sm:items-center sm:justify-between">
      <div className="min-w-0">
        <p className="break-all font-semibold text-slate-900">{link.short_url}</p>
        <p className="mt-1 truncate text-sm text-slate-600">{link.destination_url}</p>
        <p className="mt-2 text-xs text-slate-500">{link.workspace_name} · {link.click_count} {link.click_count === 1 ? 'click' : 'clicks'}</p>
        <p className="mt-1 text-xs text-rose-700">Permanent deletion {new Date(link.erase_at).toLocaleString()}</p>
      </div>
      <Button variant="secondary" disabled={busyLink === link.link_id} onClick={() => void restore(link)}>
        {busyLink === link.link_id ? 'Restoring…' : 'Restore'}
      </Button>
    </article>)}</div>}
  </>
}
