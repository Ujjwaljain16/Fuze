import { useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { getResetProof, clearResetProof, OAUTH_MODES, resetPassword, startGoogleOAuth } from '../services/oauth'
import { Button } from '../components/ui/Button'
import { cx, focusRing } from '../components/ui/classes'
import { FormField, TextField } from '../components/ui/Field'
import { usePageTitle } from '../hooks/usePageTitle'

const linkClass = cx('rounded-sm text-accent hover:underline', focusRing)

export default function ResetPassword() {
  usePageTitle('Reset your password')
  const navigate = useNavigate()
  const [proven, setProven] = useState(() => Boolean(getResetProof()))
  const [password, setPassword] = useState('')
  const [again, setAgain] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const start = () => {
    try {
      startGoogleOAuth(OAUTH_MODES.RESET)
    } catch (err) {
      setError(err.message)
    }
  }

  const submit = async (e) => {
    e.preventDefault()
    if (password.length < 8 || !/[A-Za-z]/.test(password) || !/\d/.test(password)) {
      setError('Use at least 8 characters, with a letter and a number.')
      return
    }
    if (password !== again) {
      setError('Passwords do not match.')
      return
    }
    setError('')
    setBusy(true)
    try {
      await resetPassword(password)
      navigate('/dashboard', { replace: true })
    } catch (err) {
      const { error: code, message } = err.response?.data || {}
      if (code === 'reset_rejected' || code === 'invalid_oauth_token') {
        // Another Google account, or a sign-in that ran out: only starting again helps.
        clearResetProof()
        setProven(false)
      }
      setError(message || "Couldn't reset the password. Try again.")
      setBusy(false)
    }
  }

  return (
    <div className="page flex min-h-screen flex-col items-center px-4 pb-16 pt-10 md:pt-16">
      <div className="w-full max-w-[400px]">
        <Link to="/" className={cx('inline-flex items-center gap-2 rounded-sm text-title font-semibold text-ink', focusRing)}>
          <span aria-hidden="true" className="logo-mark size-5" />
          Fuze
        </Link>
        <h1 className="mt-8 text-heading font-semibold tracking-[-0.01em] text-ink">
          {proven ? 'Choose a new password' : 'Reset your password'}
        </h1>
        <p className="mt-2 text-body text-muted">
          {proven
            ? 'This signs you out everywhere else.'
            : 'Sign in to Google with the same email address as your Fuze account. That shows the address is yours, and then you can choose a new password.'}
        </p>

        <div aria-live="polite" className="mt-4 empty:hidden">
          {error && <p role="alert" className="rounded-md border border-danger/40 px-3 py-2 text-small text-danger">{error}</p>}
        </div>

        {proven ? (
          <form className="mt-5 space-y-4" onSubmit={submit} aria-busy={busy}>
            <FormField label="New password" htmlFor="reset-password" hint="At least 8 characters, with a letter and a number.">
              <TextField id="reset-password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" disabled={busy} required />
            </FormField>
            <FormField label="Confirm new password" htmlFor="reset-password-again">
              <TextField id="reset-password-again" type="password" value={again} onChange={(e) => setAgain(e.target.value)} autoComplete="new-password" disabled={busy} required />
            </FormField>
            <Button type="submit" variant="primary" className="w-full" disabled={busy}>
              {busy ? 'Saving…' : 'Save and log in'}
            </Button>
          </form>
        ) : (
          <>
            <Button variant="primary" className="mt-5 w-full" onClick={start}>Continue with Google</Button>
            <p className="mt-5 text-small text-muted">
              Afterwards you can also log in with that Google account. If your email isn&apos;t a Google account,{' '}
              <a href="https://accounts.google.com/signup" target="_blank" rel="noopener noreferrer" className={linkClass}>
                Google can make one
              </a>{' '}
              for the address you already have.
            </p>
          </>
        )}
        <p className="mt-6 text-small text-muted">
          <Link to="/login" className={linkClass}>Back to log in</Link>
        </p>
      </div>
    </div>
  )
}
