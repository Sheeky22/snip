import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode } from 'react'

export function Brand({ compact = false }: { compact?: boolean }) {
  return (
    <div className={`flex items-center gap-3 ${compact ? '' : 'justify-center'}`}>
      <span className="grid size-10 place-items-center rounded-xl bg-indigo-700 text-lg font-black tracking-tight text-white">s/</span>
      <span className="text-2xl font-extrabold tracking-tight text-slate-950">snip</span>
    </div>
  )
}

export function Button({
  variant = 'primary',
  className = '',
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'primary' | 'secondary' | 'danger' | 'plain' }) {
  const base = 'inline-flex min-h-11 items-center justify-center rounded-xl px-4 py-2.5 text-sm font-bold transition focus-visible:outline-2 focus-visible:outline-offset-2 disabled:cursor-not-allowed disabled:opacity-60'
  const styles = {
    primary: 'bg-indigo-700 text-white hover:bg-indigo-800 focus-visible:outline-indigo-700',
    secondary: 'border border-slate-300 bg-white text-slate-800 hover:bg-slate-50 focus-visible:outline-indigo-700',
    danger: 'border border-rose-200 bg-white text-rose-700 hover:bg-rose-50 focus-visible:outline-rose-600',
    plain: 'text-indigo-700 hover:bg-indigo-50 focus-visible:outline-indigo-700',
  }
  return <button className={`${base} ${styles[variant]} ${className}`} {...props} />
}

export function Field({
  label,
  hint,
  className = '',
  ...props
}: InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: string }) {
  return (
    <label className={`block space-y-1.5 ${className}`}>
      <span className="block text-sm font-semibold text-slate-800">{label}</span>
      <input
        className="min-h-11 w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-[15px] text-slate-900 outline-none transition placeholder:text-slate-400 focus:border-indigo-600 focus:ring-4 focus:ring-indigo-100 disabled:bg-slate-100"
        {...props}
      />
      {hint && <span className="block text-xs leading-5 text-slate-500">{hint}</span>}
    </label>
  )
}

export function Alert({ children, tone = 'error' }: { children: ReactNode; tone?: 'error' | 'success' }) {
  return (
    <div role="status" className={`rounded-xl border px-4 py-3 text-sm ${tone === 'error' ? 'border-rose-200 bg-rose-50 text-rose-800' : 'border-emerald-200 bg-emerald-50 text-emerald-800'}`}>
      {children}
    </div>
  )
}

export function PageHeading({ eyebrow, title, description, action }: {
  eyebrow?: string
  title: string
  description?: string
  action?: ReactNode
}) {
  return (
    <div className="mb-7 flex flex-wrap items-end justify-between gap-4">
      <div>
        {eyebrow && <p className="mb-1 text-xs font-bold uppercase tracking-[0.16em] text-indigo-700">{eyebrow}</p>}
        <h1 className="text-3xl font-extrabold tracking-tight text-slate-950">{title}</h1>
        {description && <p className="mt-1.5 max-w-2xl text-sm leading-6 text-slate-600">{description}</p>}
      </div>
      {action}
    </div>
  )
}
