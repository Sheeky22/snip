import { useEffect, useState } from 'react'
import { Alert, PageHeading } from '../components/ui'
import { apiRequest } from '../lib/api'

type SharedLink = { link_id: string; destination_url: string; short_url: string; expires_at: string; workspace_id: string; click_count: number }

export function SharedLinksPage() {
  const [links, setLinks] = useState<SharedLink[]>([])
  const [error, setError] = useState('')
  useEffect(() => {
    apiRequest<SharedLink[]>('/links/shared-with-me').then(setLinks).catch((reason: unknown) => setError(reason instanceof Error ? reason.message : 'Could not load shared links.'))
  }, [])
  return <><PageHeading title="Shared with me" description="Links shared with you for temporary view access." />{error && <Alert>{error}</Alert>}{links.length === 0 ? <p className="rounded-xl border bg-white p-5 text-sm text-slate-600">No active links have been shared with you.</p> : <div className="space-y-3">{links.map((link) => <article key={link.link_id} className="rounded-xl border bg-white p-4"><div className="flex flex-wrap items-center gap-x-3 gap-y-1"><a href={link.short_url} target="_blank" rel="noreferrer" className="font-semibold text-indigo-700 underline">{link.short_url}</a><span className="text-xs font-medium text-slate-500">{link.click_count} {link.click_count === 1 ? 'click' : 'clicks'}</span></div><p className="mt-1 truncate text-sm text-slate-600">{link.destination_url}</p><p className="mt-2 text-xs text-slate-500">View access expires {new Date(link.expires_at).toLocaleString()}</p></article>)}</div>}</>
}
