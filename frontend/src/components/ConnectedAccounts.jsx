import { useEffect, useState } from 'react'
import api from '../services/api'
import { startGoogleOAuth, OAUTH_MODES } from '../services/oauth'
import { Button } from './ui/Button'

const ConnectedAccounts = () => {
  const [connected, setConnected] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    api.get('/api/profile')
      .then((res) => setConnected(Boolean(res.data?.google_connected)))
      .catch(() => setConnected(false))
  }, [])

  const connect = () => {
    setError(null)
    try {
      startGoogleOAuth(OAUTH_MODES.LINK)
    } catch (err) {
      setError(err.message)
    }
  }

  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-4">
        <p className="text-body text-muted">
          {connected ? 'You can sign in with Google.' : 'Connect the Google account that uses this email.'}
        </p>
        {connected ? (
          <span className="text-small font-medium text-ink">Connected</span>
        ) : (
          <Button onClick={connect} disabled={connected === null}>Connect Google</Button>
        )}
      </div>
      {error && <p role="alert" className="mt-2 text-small text-danger">{error}</p>}
    </div>
  )
}

export default ConnectedAccounts
