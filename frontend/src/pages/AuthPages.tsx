import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { useAuth } from '../auth/useAuth'
import { Alert, Brand, Button, Field } from '../components/ui'
import { API_BASE_URL, apiRequest } from '../lib/api'
import { getLandingPath, matchesCompanyDomain, normalizeCompanyDomain } from '../lib/workflows'

function AuthFrame({ children, footer }: { children: ReactNode; footer?: ReactNode }) {
  return (
    <main className="min-h-screen bg-slate-50 px-4 py-9">
      <div className="mx-auto max-w-[500px]">
        <Brand />
        <section className="mt-8 rounded-3xl border border-slate-200 bg-white p-6 shadow-sm sm:p-9">
          {children}
        </section>
        {footer && <div className="mt-6 text-center text-sm text-slate-500">{footer}</div>}
      </div>
    </main>
  )
}

function AuthTitle({ title, description }: { title: string; description: string }) {
  return (
    <div className="mb-7">
      <h1 className="text-3xl font-extrabold tracking-tight text-slate-950">{title}</h1>
      <p className="mt-2 text-[15px] leading-6 text-slate-600">{description}</p>
    </div>
  )
}

type TokenResponse = { token?: string; token_hash?: string }
type LoginChallengeResponse = { challenge_id?: string }

function readToken(response: TokenResponse): string {
  const token = response.token_hash ?? response.token
  if (!token) throw new Error('The server did not return an access token.')
  return token
}

function readChallengeId(response: LoginChallengeResponse): string {
  if (!response.challenge_id) throw new Error('The server did not start OTP verification.')
  return response.challenge_id
}

export function LoginPage() {
  const [email, setEmail] = useState('')
  const [pwd, setPwd] = useState('')
  const [otp, setOtp] = useState('')
  const [challengeId, setChallengeId] = useState('')
  const [otpStep, setOtpStep] = useState(false)
  const [error, setError] = useState('')
  const [flowMessage, setFlowMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const auth = useAuth()
  const location = useLocation()
  const navigate = useNavigate()
  const locationState = location.state as { message?: unknown; error?: unknown } | null
  const notice = typeof locationState?.message === 'string' ? locationState.message : ''
  const locationError = typeof locationState?.error === 'string' ? locationState.error : ''

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      const response = await apiRequest<LoginChallengeResponse>('/auth/login', {
        method: 'POST',
        body: { email, pwd },
      })
      setChallengeId(readChallengeId(response))
      setPwd('')
      setOtp('')
      setFlowMessage(`We sent a verification code to ${email}.`)
      setOtpStep(true)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Unable to sign in.')
    } finally {
      setBusy(false)
    }
  }

  async function verifyOtp(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      const response = await apiRequest<TokenResponse>('/auth/login/otp/verify', {
        method: 'POST',
        body: { challenge_id: challengeId, otp },
      })
      const role = auth.signIn(readToken(response))
      navigate(getLandingPath(role), { replace: true })
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Unable to verify the code.')
    } finally {
      setBusy(false)
    }
  }

  async function resendOtp() {
    if (!challengeId) {
      setError('Sign in with your password again to request a new code.')
      setOtpStep(false)
      return
    }
    setError('')
    setBusy(true)
    try {
      const response = await apiRequest<LoginChallengeResponse>('/auth/login/otp/resend', {
        method: 'POST',
        body: { challenge_id: challengeId },
      })
      setChallengeId(readChallengeId(response))
      setOtp('')
      setFlowMessage(`A new verification code was sent to ${email}.`)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Unable to resend the code.')
    } finally {
      setBusy(false)
    }
  }

  function returnToPasswordStep() {
    setOtpStep(false)
    setChallengeId('')
    setOtp('')
    setError('')
    setFlowMessage('')
  }

  return (
    <AuthFrame footer={<>New to Snip? <Link className="font-bold text-indigo-700 hover:underline" to="/signup">Create a company</Link></>}>
      <AuthTitle title="Sign in to Snip" description="Use your company account to open your workspaces." />
      {locationError && <div className="mb-5"><Alert>{locationError}</Alert></div>}
      {(flowMessage || notice) && <div className="mb-5"><Alert tone="success">{flowMessage || notice}</Alert></div>}
      {error && <div className="mb-5"><Alert>{error}</Alert></div>}
      {otpStep ? (
        <>
          <form className="space-y-4" onSubmit={verifyOtp}>
            <Field
              label="Email verification code"
              type="text"
              inputMode="numeric"
              autoComplete="one-time-code"
              pattern="[0-9]{6}"
              maxLength={6}
              required
              autoFocus
              value={otp}
              onChange={(event) => setOtp(event.target.value)}
            />
            <Button className="w-full" type="submit" disabled={busy}>
              {busy ? 'Verifying…' : 'Verify and sign in'}
            </Button>
          </form>
          <div className="mt-4 flex justify-between text-sm">
            <Button className="px-0" variant="plain" type="button" disabled={busy} onClick={resendOtp}>
              Resend code
            </Button>
            <Button className="px-0" variant="plain" type="button" disabled={busy} onClick={returnToPasswordStep}>
              Back to sign in
            </Button>
          </div>
        </>
      ) : (
        <form className="space-y-4" onSubmit={submit}>
          <Field label="Work email" type="email" autoComplete="email" required value={email} onChange={(event) => setEmail(event.target.value)} />
          <Field label="Password" type="password" autoComplete="current-password" required value={pwd} onChange={(event) => setPwd(event.target.value)} />
          <div className="flex justify-end">
            <Link className="text-sm font-semibold text-indigo-700 hover:underline" to="/forgot-password">Forgot password?</Link>
          </div>
          <Button className="w-full" type="submit" disabled={busy}>{busy ? 'Signing in…' : 'Sign in with password'}</Button>
        </form>
      )}
      <div className="my-5 flex items-center gap-3 text-xs font-medium text-slate-400">
        <span className="h-px flex-1 bg-slate-200" /> OR <span className="h-px flex-1 bg-slate-200" />
      </div>
      <Button className="w-full" variant="secondary" type="button" onClick={() => window.location.assign(`${API_BASE_URL}/oauth/google`)}>
        <span className="mr-2 font-black text-indigo-700">G</span> Sign in with Google
      </Button>
    </AuthFrame>
  )
}

type SignupFields = {
  company_name: string
  domain_name: string
  pwd: string
  name: string
  email: string
}

const emptySignup: SignupFields = {
  company_name: '',
  domain_name: '',
  pwd: '',
  name: '',
  email: '',
}

export function SignupPage() {
  const [search] = useSearchParams()
  const handoff = search.get('google_handoff')
  const googleEmail = search.get('email') ?? ''
  const googleName = search.get('name') ?? ''
  const [fields, setFields] = useState<SignupFields>({ ...emptySignup, email: googleEmail, name: googleName })
  const [otp, setOtp] = useState('')
  const [otpSent, setOtpSent] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const auth = useAuth()
  const navigate = useNavigate()

  function update<K extends keyof SignupFields>(key: K, value: SignupFields[K]) {
    setFields((current) => ({ ...current, [key]: value }))
  }

  function normalizedFields(): SignupFields {
    const domain_name = normalizeCompanyDomain(fields.domain_name)
    if (!matchesCompanyDomain(fields.email, domain_name)) {
      throw new Error('Use an email address that matches your company domain.')
    }
    return { ...fields, domain_name }
  }

  async function requestOtp(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setSuccess('')
    setBusy(true)
    try {
      const signup = normalizedFields()
      await apiRequest('/auth/signup/otp/request', { method: 'POST', body: signup })
      setOtpSent(true)
      setSuccess('If the company details are available, a verification code has been sent to your email.')
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not send the verification code.')
    } finally {
      setBusy(false)
    }
  }

  async function resendOtp() {
    setError('')
    setSuccess('')
    setBusy(true)
    try {
      await apiRequest('/auth/signup/otp/resend', { method: 'POST', body: { email: fields.email } })
      setSuccess('A new verification code has been requested.')
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not resend the verification code.')
    } finally {
      setBusy(false)
    }
  }

  async function submitSignup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setSuccess('')
    setBusy(true)
    try {
      const signup = normalizedFields()
      if (handoff) {
        const response = await apiRequest<TokenResponse>('/oauth/google/signup', {
          method: 'POST',
          body: { handoff_token: handoff, company_name: signup.company_name, domain_name: signup.domain_name },
        })
        const role = auth.signIn(readToken(response))
        navigate(getLandingPath(role), { replace: true })
      } else {
        await apiRequest('/auth/signup', {
          method: 'POST',
          body: { ...signup, otp },
        })
        navigate('/login', { replace: true, state: { message: 'Company created. Sign in to continue.' } })
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not create the company.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthFrame footer={<>Already have an account? <Link className="font-bold text-indigo-700 hover:underline" to="/login">Sign in</Link></>}>
      <p className="mb-2 text-xs font-bold uppercase tracking-[0.16em] text-indigo-700">{handoff ? 'Google sign-up' : 'Create your company'}</p>
      <AuthTitle
        title={handoff ? 'Set up your workspace' : 'Create your company'}
        description={handoff ? 'Finish setting up your company. Your Google account will be its first admin.' : 'Create a company account and invite your team when setup is complete.'}
      />
      {(error || success) && <div className="mb-5">{error ? <Alert>{error}</Alert> : <Alert tone="success">{success}</Alert>}</div>}
      <form className="space-y-4" onSubmit={handoff || otpSent ? submitSignup : requestOtp}>
        <Field label="Your full name" autoComplete="name" required value={fields.name} disabled={Boolean(handoff)} onChange={(event) => update('name', event.target.value)} />
        <Field label="Work email" type="email" autoComplete="email" required value={fields.email} disabled={Boolean(handoff)} onChange={(event) => update('email', event.target.value)} />
        <Field label="Company name" autoComplete="organization" required value={fields.company_name} onChange={(event) => update('company_name', event.target.value)} />
        <Field label="Company email domain" required placeholder="example.com" value={fields.domain_name} onChange={(event) => update('domain_name', event.target.value)} hint="Use your company domain, not a personal email provider." />
        {!handoff && <Field label="Password" type="password" autoComplete="new-password" minLength={8} required value={fields.pwd} onChange={(event) => update('pwd', event.target.value)} />}
        {otpSent && !handoff && (
          <div className="space-y-2">
            <Field label="Email verification code" inputMode="numeric" autoComplete="one-time-code" required value={otp} onChange={(event) => setOtp(event.target.value)} />
            <button type="button" disabled={busy} onClick={resendOtp} className="text-sm font-semibold text-indigo-700 hover:underline disabled:opacity-50">Resend code</button>
          </div>
        )}
        {handoff && <p className="rounded-xl bg-indigo-50 px-3 py-2 text-sm text-indigo-900">Google account: <strong>{googleEmail}</strong></p>}
        <Button className="w-full" type="submit" disabled={busy}>
          {busy ? 'Please wait…' : handoff ? 'Create company' : otpSent ? 'Verify code and create company' : 'Send verification code'}
        </Button>
      </form>
    </AuthFrame>
  )
}

export function ForgotPasswordPage() {
  const [email, setEmail] = useState('')
  const [otp, setOtp] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [requested, setRequested] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const navigate = useNavigate()

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setSuccess('')
    setBusy(true)
    try {
      if (!requested) {
        await apiRequest('/auth/password-reset/otp/request', { method: 'POST', body: { email } })
        setRequested(true)
        setSuccess('If the account is active, a verification code has been sent.')
      } else {
        await apiRequest('/auth/password-reset/otp/complete', {
          method: 'POST',
          body: { email, otp, new_password: newPassword },
        })
        navigate('/login', { replace: true, state: { message: 'Password updated. Sign in with your new password.' } })
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Password reset could not be completed.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthFrame footer={<Link className="font-bold text-indigo-700 hover:underline" to="/login">Back to sign in</Link>}>
      <AuthTitle title="Reset your password" description="We’ll send a one-time code to your account email." />
      {(error || success) && <div className="mb-5">{error ? <Alert>{error}</Alert> : <Alert tone="success">{success}</Alert>}</div>}
      <form className="space-y-4" onSubmit={submit}>
        <Field label="Work email" type="email" autoComplete="email" required value={email} disabled={requested} onChange={(event) => setEmail(event.target.value)} />
        {requested && <>
          <Field label="Verification code" inputMode="numeric" autoComplete="one-time-code" required value={otp} onChange={(event) => setOtp(event.target.value)} />
          <Field label="New password" type="password" autoComplete="new-password" minLength={8} required value={newPassword} onChange={(event) => setNewPassword(event.target.value)} />
        </>}
        <Button className="w-full" type="submit" disabled={busy}>{busy ? 'Please wait…' : requested ? 'Update password' : 'Send verification code'}</Button>
      </form>
    </AuthFrame>
  )
}

export function InviteAcceptPage() {
  const [search] = useSearchParams()
  const token = search.get('token') ?? ''
  const [validating, setValidating] = useState(Boolean(token))
  const [email, setEmail] = useState('')
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const auth = useAuth()
  const navigate = useNavigate()

  useEffect(() => {
    let active = true
    if (!token) return () => { active = false }
    apiRequest<{ valid: boolean; verified_email: string; name: string }>('/invite/accept/validate', {
      method: 'POST',
      body: { token },
    }).then((result) => {
      if (active) {
        setEmail(result.verified_email)
        setName(result.name)
      }
    }).catch((reason: unknown) => {
      if (active) setError(reason instanceof Error ? reason.message : 'This invitation is no longer valid.')
    }).finally(() => {
      if (active) setValidating(false)
    })
    return () => { active = false }
  }, [token])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      const result = await apiRequest<TokenResponse>('/invite/accept', {
        method: 'POST',
        body: { token, new_password: password },
      })
      const role = auth.signIn(readToken(result))
      navigate(getLandingPath(role), { replace: true })
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not activate this account.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthFrame footer={<Link className="font-bold text-indigo-700 hover:underline" to="/login">Go to sign in</Link>}>
      <AuthTitle title="Accept your invitation" description="Set a password to activate your Snip account." />
      {validating && <p className="text-sm text-slate-600">Checking invitation…</p>}
      {(error || !token) && <Alert>{error || 'This invitation link is missing its token.'}</Alert>}
      {!validating && !error && Boolean(token) && (
        <form className="space-y-4" onSubmit={submit}>
          <p className="rounded-xl bg-slate-50 px-3 py-2 text-sm text-slate-700">{name} · {email}</p>
          <Field label="Create password" type="password" autoComplete="new-password" minLength={8} required value={password} onChange={(event) => setPassword(event.target.value)} />
          <Button className="w-full" type="submit" disabled={busy}>{busy ? 'Activating…' : 'Set password and continue'}</Button>
        </form>
      )}
    </AuthFrame>
  )
}

export function OAuthCallbackPage() {
  const [error] = useState(() => new URLSearchParams(window.location.hash.slice(1)).has('token') ? '' : 'Google sign-in did not return an access token. Please try again.')
  const processed = useRef(false)
  const auth = useAuth()
  const navigate = useNavigate()

  useEffect(() => {
    if (processed.current) return
    processed.current = true
    const token = new URLSearchParams(window.location.hash.slice(1)).get('token')
    window.history.replaceState({}, '', '/oauth/callback')
    if (!token) return
    try {
      const role = auth.signIn(token)
      navigate(getLandingPath(role), { replace: true })
    } catch (reason) {
      navigate('/login', {
        replace: true,
        state: { error: reason instanceof Error ? reason.message : 'Google sign-in could not be completed.' },
      })
    }
  }, [auth, navigate])

  return (
    <AuthFrame>
      <AuthTitle title={error ? 'Sign-in failed' : 'Finishing sign-in'} description={error || 'Connecting your Google account to Snip…'} />
      {error && <Link className="font-semibold text-indigo-700 hover:underline" to="/login">Return to sign in</Link>}
    </AuthFrame>
  )
}
