import { useEffect, useState } from 'react'
import { Loader2 } from 'lucide-react'
import { useNavigate } from 'react-router'
import { completeOAuth, readOAuthRedirect } from '../services/oauth'
import { getSafeInternalRedirect } from '../utils/urlSafety'
import { buttonClass, cx } from '../components/ui/classes'

const EXCHANGE_LOCK_KEY = 'oauth_exchange_in_progress'

export default function OAuthCallback() {
  const navigate = useNavigate()
  const [error, setError] = useState(null)
  const [errorCode, setErrorCode] = useState(null)

  useEffect(() => {
    const handleCallback = async () => {
      if (sessionStorage.getItem(EXCHANGE_LOCK_KEY) === '1') {
        return
      }
      sessionStorage.setItem(EXCHANGE_LOCK_KEY, '1')

      const redirect = readOAuthRedirect()
      // Strip the token from the address bar and history before doing anything else.
      if (window.location.hash || window.location.search) {
        window.history.replaceState({}, document.title, '/oauth/callback')
      }

      try {
        const result = await completeOAuth(redirect)
        if (result.status === 'linked') {
          navigate('/profile?google=connected', { replace: true })
          return
        }
        if (result.status === 'reset') {
          navigate('/reset-password', { replace: true })
          return
        }
        if (result.status === 'error') {
          setErrorCode(result.code)
          setError(result.message)
          return
        }

        // Back to where the user was going (a shared link), else the dashboard.
        const destination = getSafeInternalRedirect(result.redirect)
        navigate(destination, { replace: true })
        // Mobile/PWA fallback: if SPA navigation doesn't take effect, force location redirect.
        setTimeout(() => {
          if (window.location.pathname === '/oauth/callback') {
            window.location.replace(destination)
          }
        }, 700)
      } finally {
        sessionStorage.removeItem(EXCHANGE_LOCK_KEY)
      }
    }

    handleCallback()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  return (
    <div className="page flex min-h-screen items-center justify-center px-4">
      <div className="max-w-[400px]" role={error ? 'alert' : 'status'}>
        {error ? (
          <>
            <h1 className="text-title font-semibold text-ink">
              {errorCode === 'account_link_required' ? 'You already have an account' : 'Google sign-in didn’t finish'}
            </h1>
            <p className="mt-2 text-body text-muted">{error}</p>
            <a href="/login" className={cx(buttonClass({ variant: 'primary' }), 'mt-5')}>
              {errorCode === 'account_link_required' ? 'Log in with your password' : 'Back to log in'}
            </a>
            {errorCode === 'account_link_required' && (
              <a href="/reset-password" className={cx(buttonClass(), 'ml-2 mt-5')}>Reset password</a>
            )}
          </>
        ) : (
          <div className="flex items-center gap-3">
            <Loader2 aria-hidden="true" className="size-5 animate-spin text-faint motion-reduce:animate-none" />
            <div>
              <h1 className="text-body font-semibold text-ink">Signing you in</h1>
              <p className="text-small text-muted">You’ll be taken to Fuze in a moment.</p>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
