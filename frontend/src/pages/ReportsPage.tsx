import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Alert, Button, PageHeading } from '../components/ui'
import { apiRequest } from '../lib/api'

type Workspace = { id: string; name: string; myRole: 'coordinator' | 'member' | 'viewer' }
type Report = {
  id: string
  workspace_id: string
  workspace_name: string
  requested_by: string
  format: 'csv' | 'pdf'
  start_at: string
  end_at: string
  status: 'queued' | 'running' | 'ready' | 'failed' | 'cancelled'
  progress: number
  error_message: string | null
  created_at: string
  expires_at: string | null
}
type RangePreset = '7d' | '30d' | 'custom'

function localDateTime(date: Date) {
  const offset = date.getTimezoneOffset() * 60_000
  return new Date(date.getTime() - offset).toISOString().slice(0, 16)
}

function requestedLabel(value: string) {
  const minutes = Math.max(0, Math.floor((Date.now() - new Date(value).getTime()) / 60_000))
  if (minutes < 1) return 'Just now'
  if (minutes < 60) return `${minutes} min ago`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours} h ago`
  return new Date(value).toLocaleDateString()
}

export function ReportsPage() {
  const [workspaces, setWorkspaces] = useState<Workspace[]>([])
  const [reports, setReports] = useState<Report[]>([])
  const [workspaceId, setWorkspaceId] = useState('')
  const [format, setFormat] = useState<'csv' | 'pdf'>('pdf')
  const [rangePreset, setRangePreset] = useState<RangePreset>('7d')
  const [startAt, setStartAt] = useState(localDateTime(new Date(Date.now() - 7 * 86400_000)))
  const [endAt, setEndAt] = useState(localDateTime(new Date()))
  const [emailNotification, setEmailNotification] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const load = useCallback(async () => {
    try {
      const [workspaceRows, reportRows] = await Promise.all([
        apiRequest<Workspace[]>('/workspace/'),
        apiRequest<Report[]>('/reports'),
      ])
      setWorkspaces(workspaceRows)
      setWorkspaceId((current) => current || workspaceRows[0]?.id || '')
      setReports(reportRows)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not load reports.')
    }
  }, [])

  useEffect(() => { void load() }, [load])

  useEffect(() => {
    const active = reports.filter((report) => report.status === 'queued' || report.status === 'running')
    if (!active.length) return
    const timer = window.setInterval(() => {
      void Promise.all(active.map((report) => apiRequest<Report>(`/reports/${report.id}`).catch(() => null)))
        .then((updates) => {
          const received = updates.filter((report): report is Report => report !== null)
          if (!received.length) return
          const ready = received.find((item) => item.status === 'ready')
          const failed = received.find((item) => item.status === 'failed')
          if (ready) setNotice(`${ready.workspace_name} report is ready to download.`)
          else if (failed) setNotice(`${failed.workspace_name} report failed after retries.`)
          setReports((current) => current.map((report) => received.find((next) => next.id === report.id) ?? report))
        })
    }, 2000)
    return () => window.clearInterval(timer)
  }, [reports])

  async function requestReport(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true); setError(''); setNotice('')
    try {
      let start: Date
      const end = rangePreset === 'custom' ? new Date(endAt) : new Date()
      if (rangePreset === 'custom') start = new Date(startAt)
      else {
        start = new Date(end)
        start.setDate(start.getDate() - (rangePreset === '7d' ? 7 : 30))
      }
      const report = await apiRequest<Report>('/reports', {
        method: 'POST',
        body: { workspace_id: workspaceId, start_at: start.toISOString(), end_at: end.toISOString(), format, email_notification: emailNotification },
      })
      setReports((current) => [report, ...current])
      setNotice(`Report queued. You can leave this page; job ${report.id} will keep running.`)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not queue report.')
    } finally { setBusy(false) }
  }

  async function download(report: Report) {
    setError('')
    try {
      const result = await apiRequest<{ url: string }>(`/reports/${report.id}/download`)
      window.location.assign(result.url)
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not download report.') }
  }

  async function retry(report: Report) {
    setError('')
    try {
      const next = await apiRequest<Report>(`/reports/${report.id}/retry`, { method: 'POST' })
      setReports((current) => [next, ...current])
      setNotice(`Retry queued as job ${next.id}.`)
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not retry report.') }
  }

  async function cancel(report: Report) {
    try {
      const updated = await apiRequest<Report>(`/reports/${report.id}/cancel`, { method: 'POST' })
      setReports((current) => current.map((item) => item.id === updated.id ? updated : item))
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not cancel report.') }
  }

  return <>
    <PageHeading title="Reports" description="Click analytics as PDF or CSV. Reports are built in the background — you can leave this page." />
    {error && <div className="mb-4"><Alert>{error}</Alert></div>}
    {notice && <p role="status" className="mb-4 rounded-xl border border-indigo-200 bg-indigo-50 p-3 text-sm text-indigo-800">{notice}</p>}
    <p className="mb-6 rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-3 text-sm text-indigo-800">Status updates appear here and, if selected, you’ll get an email when a report is ready. Download links last 7 days.</p>

    <form onSubmit={(event) => void requestReport(event)} className="mb-7 rounded-2xl border border-slate-200 bg-white p-5">
      <h2 className="mb-4 text-lg font-bold text-slate-900">New report</h2>
      <div className="grid gap-4 md:grid-cols-3">
        <label className="block text-sm font-semibold text-slate-800">Workspace<select required value={workspaceId} onChange={(event) => setWorkspaceId(event.target.value)} className="mt-1.5 min-h-11 w-full rounded-xl border border-slate-300 bg-white px-3 text-sm">{workspaces.map((workspace) => <option key={workspace.id} value={workspace.id}>{workspace.name}</option>)}</select></label>
        <label className="block text-sm font-semibold text-slate-800">Date range<select value={rangePreset} onChange={(event) => setRangePreset(event.target.value as RangePreset)} className="mt-1.5 min-h-11 w-full rounded-xl border border-slate-300 bg-white px-3 text-sm"><option value="7d">Last 7 days</option><option value="30d">Last 30 days</option><option value="custom">Choose dates</option></select></label>
        <label className="block text-sm font-semibold text-slate-800">Format<select value={format} onChange={(event) => setFormat(event.target.value as 'csv' | 'pdf')} className="mt-1.5 min-h-11 w-full rounded-xl border border-slate-300 bg-white px-3 text-sm"><option value="pdf">PDF — charts + tables</option><option value="csv">CSV — click details</option></select></label>
        {rangePreset === 'custom' && <><label className="block text-sm font-semibold text-slate-800">From<input type="datetime-local" required value={startAt} onChange={(event) => setStartAt(event.target.value)} className="mt-1.5 min-h-11 w-full rounded-xl border border-slate-300 px-3 text-sm" /></label><label className="block text-sm font-semibold text-slate-800">To<input type="datetime-local" required value={endAt} onChange={(event) => setEndAt(event.target.value)} className="mt-1.5 min-h-11 w-full rounded-xl border border-slate-300 px-3 text-sm" /></label></>}
      </div>
      <div className="mt-5 flex flex-wrap items-center justify-between gap-4">
        <label className="flex items-center gap-2 text-sm text-slate-700"><input type="checkbox" checked={emailNotification} onChange={(event) => setEmailNotification(event.target.checked)} />Email me when it’s ready</label>
        <Button disabled={busy || !workspaceId}>{busy ? 'Queuing…' : 'Generate report'}</Button>
      </div>
    </form>

    <section className="rounded-2xl border border-slate-200 bg-white p-5">
      <h2 className="mb-4 text-lg font-bold text-slate-900">Recent reports</h2>
      {reports.length === 0 ? <p className="py-5 text-sm text-slate-600">No reports yet.</p> : <div className="overflow-x-auto"><table className="w-full min-w-[760px] text-left text-sm">
        <thead className="border-b border-slate-200 text-xs font-bold text-slate-500"><tr><th className="px-2 py-3">Report</th><th className="px-2 py-3">Requested by</th><th className="px-2 py-3">Status</th><th className="px-2 py-3">Requested</th><th className="px-2 py-3">Action</th></tr></thead>
        <tbody className="divide-y divide-slate-100">{reports.map((report) => <tr key={report.id}>
          <td className="px-2 py-4"><p className="font-bold text-slate-900">{report.workspace_name} clicks · {new Date(report.start_at).toLocaleDateString()} – {new Date(report.end_at).toLocaleDateString()}</p><p className="mt-1 text-xs uppercase text-slate-500">{report.format} · {report.workspace_name}</p></td>
          <td className="px-2 py-4 text-slate-700">{report.requested_by}</td>
          <td className="px-2 py-4"><span className={`inline-flex rounded-full px-3 py-1 text-xs font-bold ${report.status === 'ready' ? 'bg-emerald-50 text-emerald-800' : report.status === 'failed' ? 'bg-rose-50 text-rose-800' : report.status === 'cancelled' ? 'bg-slate-100 text-slate-600' : report.status === 'queued' ? 'bg-amber-50 text-amber-800' : 'bg-indigo-50 text-indigo-800'}`}>{report.status}</span>{report.status === 'running' && <div className="mt-2 w-32"><div className="h-1.5 overflow-hidden rounded-full bg-indigo-100"><div className="h-full bg-indigo-600 transition-all" style={{ width: `${report.progress}%` }} /></div><p className="mt-1 text-[11px] text-slate-500">{report.progress}% · building report</p></div>}{report.status === 'failed' && <p className="mt-1 max-w-56 text-xs text-rose-700">{report.error_message}</p>}</td>
          <td className="px-2 py-4 whitespace-nowrap text-slate-700">{requestedLabel(report.created_at)}</td>
          <td className="px-2 py-4">{report.status === 'ready' ? <div><Button onClick={() => void download(report)}>Download</Button><p className="mt-1 text-[11px] text-slate-500">expires in 7 days</p></div> : report.status === 'failed' ? <Button variant="secondary" onClick={() => void retry(report)}>Try again</Button> : report.status === 'queued' || report.status === 'running' ? <Button variant="secondary" onClick={() => void cancel(report)}>Cancel</Button> : <span className="text-xs text-slate-400">—</span>}</td>
        </tr>)}</tbody>
      </table></div>}
    </section>
  </>
}
