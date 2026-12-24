import { useCallback, useEffect, useState } from 'react'
import { Alert, Button, PageHeading } from '../components/ui'
import { apiRequest } from '../lib/api'

type NotificationItem = {
  id: string
  event_type: string
  title: string
  body: string
  metadata: Record<string, unknown>
  created_at: string
  read_at: string | null
}
type Preference = { event_type: string; in_app: boolean; email: boolean; always_on: boolean }

const labels: Record<string, string> = {
  'report.ready': 'Report ready',
  'link.shared': 'Link shared with me',
  'share.expiring': 'Access or invite ending',
  'link.spike': 'Traffic spike on my links',
  'link.updated': 'My links changed by someone else',
  'link.deleted': 'My links moved to Trash by someone else',
  'user.disabled': 'A team member was disabled',
  'security.email': 'Security emails',
}

function showTime(value: string) {
  const date = new Date(value)
  const today = new Date().toDateString() === date.toDateString()
  return today ? date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : date.toLocaleDateString()
}

export function NotificationsPage() {
  const [items, setItems] = useState<NotificationItem[]>([])
  const [preferences, setPreferences] = useState<Preference[]>([])
  const [unreadCount, setUnreadCount] = useState(0)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState('')
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    setLoading(true); setError('')
    try {
      const [notifications, prefs, count] = await Promise.all([
        apiRequest<NotificationItem[]>('/notifications'),
        apiRequest<Preference[]>('/notification-preferences'),
        apiRequest<{ unread_count: number }>('/notifications/unread-count'),
      ])
      setItems(notifications); setPreferences(prefs); setUnreadCount(count.unread_count)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not load notifications.')
    } finally { setLoading(false) }
  }, [])

  useEffect(() => { void load() }, [load])

  async function markAllRead() {
    try {
      await apiRequest('/notifications/read-all', { method: 'POST' })
      const now = new Date().toISOString()
      setItems((current) => current.map((item) => ({ ...item, read_at: item.read_at || now })))
      setUnreadCount(0)
      window.dispatchEvent(new Event('snip:notifications-updated'))
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not mark notifications read.') }
  }

  async function markRead(item: NotificationItem) {
    if (item.read_at) return
    try {
      await apiRequest(`/notifications/${item.id}/read`, { method: 'POST' })
      setItems((current) => current.map((row) => row.id === item.id ? { ...row, read_at: new Date().toISOString() } : row))
      setUnreadCount((count) => Math.max(0, count - 1))
      window.dispatchEvent(new Event('snip:notifications-updated'))
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not mark notification read.') }
  }

  async function updatePreference(preference: Preference, key: 'in_app' | 'email', value: boolean) {
    const updated = { ...preference, [key]: value }
    setPreferences((current) => current.map((item) => item.event_type === preference.event_type ? updated : item))
    setSaving(preference.event_type); setError('')
    try {
      await apiRequest('/notification-preferences', {
        method: 'PUT',
        body: { event_type: preference.event_type, in_app: updated.in_app, email: updated.email },
      })
    } catch (reason) {
      setPreferences((current) => current.map((item) => item.event_type === preference.event_type ? preference : item))
      setError(reason instanceof Error ? reason.message : 'Could not save notification preference.')
    } finally { setSaving('') }
  }

  const today = items.filter((item) => new Date(item.created_at).toDateString() === new Date().toDateString())
  const earlier = items.filter((item) => new Date(item.created_at).toDateString() !== new Date().toDateString())
  function notificationCard(item: NotificationItem) {
    return <button key={item.id} type="button" onClick={() => void markRead(item)} className={`w-full rounded-2xl border p-4 text-left transition hover:border-indigo-200 ${item.read_at ? 'border-slate-200 bg-white' : 'border-indigo-100 bg-indigo-50/50'}`}>
      <div className="flex items-start gap-3"><span className={`mt-1 size-2.5 shrink-0 rounded-full ${item.read_at ? 'bg-slate-300' : 'bg-indigo-600'}`} /><div className="min-w-0 flex-1"><div className="flex justify-between gap-3"><p className="font-bold text-slate-900">{item.title}{!item.read_at && <span className="ml-2 text-xs font-semibold text-indigo-700">new</span>}</p><span className="shrink-0 text-xs text-slate-500">{showTime(item.created_at)}</span></div><p className="mt-1 text-sm leading-5 text-slate-600">{item.body}</p></div></div>
    </button>
  }

  return <>
    <PageHeading title="Notifications" description="Events are published once; your inbox and email preferences are separate listeners. New items load when you open this page." action={unreadCount > 0 ? <Button variant="secondary" onClick={() => void markAllRead()}>Mark all as read</Button> : undefined} />
    {error && <div className="mb-4"><Alert>{error}</Alert></div>}
    <div className="grid items-start gap-6 xl:grid-cols-[1.15fr_0.85fr]">
      <section className="space-y-3">
        {loading ? <p className="rounded-xl border bg-white p-5 text-sm text-slate-600">Loading notifications…</p> : items.length === 0 ? <p className="rounded-xl border bg-white p-5 text-sm text-slate-600">You’re all caught up.</p> : <>
          {today.length > 0 && <><h2 className="px-1 text-xs font-bold uppercase tracking-wider text-slate-500">Today</h2>{today.map(notificationCard)}</>}
          {earlier.length > 0 && <><h2 className="px-1 pt-2 text-xs font-bold uppercase tracking-wider text-slate-500">Earlier</h2>{earlier.map(notificationCard)}</>}
        </>}
      </section>
      <section className="rounded-2xl border border-slate-200 bg-white p-5">
        <h2 className="mb-1 text-lg font-bold text-slate-900">Where to tell me</h2>
        <p className="mb-3 text-sm text-slate-500">Choose in-app and email delivery for each event.</p>
        <div className="grid grid-cols-[1fr_64px_64px] items-center border-b border-slate-200 py-2 text-xs font-bold text-slate-500"><span>Event</span><span className="text-center">In-app</span><span className="text-center">Email</span></div>
        {preferences.map((preference) => <div key={preference.event_type} className="grid grid-cols-[1fr_64px_64px] items-center gap-2 border-b border-slate-100 py-3 text-sm">
          <span className="text-slate-700">{labels[preference.event_type] || preference.event_type}</span>
          <input aria-label={`${labels[preference.event_type]} in-app`} type="checkbox" checked={preference.in_app} disabled={preference.always_on || saving === preference.event_type} onChange={(event) => void updatePreference(preference, 'in_app', event.target.checked)} className="mx-auto size-4 accent-indigo-600" />
          <input aria-label={`${labels[preference.event_type]} email`} type="checkbox" checked={preference.email} disabled={preference.always_on || saving === preference.event_type} onChange={(event) => void updatePreference(preference, 'email', event.target.checked)} className="mx-auto size-4 accent-indigo-600" />
        </div>)}
        <p className="mt-4 text-xs leading-5 text-slate-500">Security emails stay on. Queue alerts are deduplicated per link per minute.</p>
      </section>
    </div>
  </>
}
