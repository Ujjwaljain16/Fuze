import { useState, useEffect } from 'react'
import { Eye, EyeOff } from 'lucide-react'
import { useErrorHandler } from '../hooks/useErrorHandler'
import api, { getApiErrorMessage } from '../services/api'
import { Button, IconButton } from './ui/Button'
import { cx, focusRing } from './ui/classes'
import { ConfirmDialog } from './ui/Dialog'
import { FormField, TextField } from './ui/Field'

const ApiKeyManager = () => {
  const { handleError, handleSuccess } = useErrorHandler()
  const [apiKey, setApiKey] = useState('')
  const [apiKeyName, setApiKeyName] = useState('')
  const [showKey, setShowKey] = useState(false)
  const [loading, setLoading] = useState(false)
  const [testing, setTesting] = useState(false)
  const [status, setStatus] = useState(null)
  const [usage, setUsage] = useState(null)
  const [confirmingRemove, setConfirmingRemove] = useState(false)

  const error = (message) => handleError(new Error(message), message)
  const success = (message) => handleSuccess(message)

  useEffect(() => {
    loadStatus()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const loadStatus = async () => {
    try {
      const response = await api.get('/api/user/api-key/status', { timeout: 10000 })
      if (response.data) {
        setStatus(response.data)
        if (response.data.has_api_key) {
          setApiKeyName(response.data.api_key_name || 'My API Key')
        } else {
          setApiKeyName('')
        }
      }
    } catch (err) {
      handleError(err, 'loading API key status', false) // no toast for the initial load
      setStatus({ has_api_key: false })
    }
  }

  const loadUsage = async () => {
    try {
      const response = await api.get('/api/user/api-key/usage')
      if (response.data) {
        setUsage(response.data)
      }
    } catch (err) {
      console.error('Error loading usage:', err)
    }
  }

  const handleSave = async (e) => {
    e.preventDefault()

    if (!apiKey.trim()) {
      error('Enter your API key')
      return
    }

    if (apiKey.length < 20) {
      error('That doesn’t look like an API key. Keys are at least 20 characters.')
      return
    }

    setLoading(true)
    try {
      const response = await api.post('/api/user/api-key', {
        api_key: apiKey.trim(),
        api_key_name: apiKeyName.trim() || 'My API Key',
      })

      if (response.data) {
        success('API key saved')

        setStatus({
          has_api_key: true,
          api_key_name: apiKeyName.trim() || 'My API Key',
        })

        const urlParams = new URLSearchParams(window.location.search)
        const wasRequired = urlParams.get('api_key_required') === 'true'

        if (wasRequired) {
          success('Your key is active. Taking you to the dashboard…')
          setTimeout(() => {
            window.location.href = '/dashboard'
          }, 2000)
        }

        setApiKey('')
        setApiKeyName('')

        await loadStatus()
        await loadUsage()

        // The onboarding modal listens for this to tick off its key step.
        window.dispatchEvent(new CustomEvent('apiKeyAdded'))
      }
    } catch (err) {
      console.error('Error saving API key:', err)
      error(getApiErrorMessage(err, "Couldn't save the API key. Try again."))
    } finally {
      setLoading(false)
    }
  }

  const handleTest = async () => {
    setTesting(true)
    try {
      const response = await api.post('/api/user/api-key/test')
      if (response.data?.valid) {
        success('Your API key works')
      } else {
        error(response.data?.message || 'The API key test failed')
      }
    } catch (err) {
      console.error('Error testing API key:', err)
      error("Couldn't test the API key. Try again.")
    } finally {
      setTesting(false)
    }
  }

  const handleRemove = async () => {
    setConfirmingRemove(false)
    setLoading(true)
    try {
      const response = await api.delete('/api/user/api-key')
      if (response.data) {
        success('API key removed')
        setApiKey('')
        setApiKeyName('')
        setStatus(null)
        setUsage(null)
        loadStatus()
      }
    } catch (err) {
      console.error('Error removing API key:', err)
      error("Couldn't remove the API key. Try again.")
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (status?.has_api_key) {
      loadUsage()
    }
  }, [status])

  const urlParams = new URLSearchParams(window.location.search)
  const sentHereForKey = urlParams.get('api_key_required') === 'true'
  const hasKey = Boolean(status?.has_api_key)

  const usageRows = usage ? [
    ['Today', usage.usage_stats?.requests_today || 0, usage.limits?.requests_per_day || 1500],
    ['This month', usage.usage_stats?.requests_this_month || 0, usage.limits?.requests_per_month || 45000],
  ] : []

  return (
    <div className={cx(sentHereForKey && !hasKey && 'rounded-md border border-accent p-4')}>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <p className="max-w-[64ch] text-body text-muted">
          Ask and recommendations work without it. Add your own key to use your own Gemini quota instead of the shared one.
        </p>
        {hasKey && <span className="text-small font-medium text-ink">In use{status.api_key_name ? `: ${status.api_key_name}` : ''}</span>}
      </div>

      <form onSubmit={handleSave} className="mt-4 max-w-[560px] space-y-5">
        <FormField
          label={hasKey ? 'Replace the key' : 'API key'}
          htmlFor="gemini-key"
          hint={(
            <>
              Get a free key from{' '}
              <a
                href="https://makersuite.google.com/app/apikey"
                target="_blank"
                rel="noopener noreferrer"
                className={cx('rounded-sm text-accent underline', focusRing)}
              >
                Google AI Studio
              </a>
              .
            </>
          )}
        >
          <div className="flex gap-1">
            <TextField
              id="gemini-key"
              className="flex-1"
              type={showKey ? 'text' : 'password'}
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              maxLength={100}
              autoComplete="off"
            />
            <IconButton icon={showKey ? EyeOff : Eye} label={showKey ? 'Hide key' : 'Show key'} onClick={() => setShowKey(!showKey)} aria-pressed={showKey} />
          </div>
        </FormField>

        <FormField label="Name" htmlFor="gemini-key-name" optional>
          <TextField id="gemini-key-name" value={apiKeyName} onChange={(e) => setApiKeyName(e.target.value)} placeholder="My personal key" />
        </FormField>

        <div className="flex flex-wrap gap-2">
          <Button type="submit" variant="primary" disabled={loading || !apiKey.trim()}>{loading ? 'Saving…' : 'Save key'}</Button>
          {hasKey && (
            <>
              <Button onClick={handleTest} disabled={testing}>{testing ? 'Testing…' : 'Test key'}</Button>
              <Button onClick={() => setConfirmingRemove(true)} disabled={loading}>Remove key</Button>
            </>
          )}
        </div>
      </form>

      {hasKey && usage && (
        <dl className="mt-6 grid max-w-[360px] grid-cols-[1fr_auto] gap-x-6 gap-y-1 text-small">
          {usageRows.map(([label, used, limit]) => (
            <div key={label} className="contents">
              <dt className="text-muted">Requests {label.toLowerCase()}</dt>
              <dd className="text-right tabular-nums text-ink">{used.toLocaleString()} of {limit.toLocaleString()}</dd>
            </div>
          ))}
        </dl>
      )}

      <ConfirmDialog
        open={confirmingRemove}
        title="Remove your API key?"
        confirmLabel="Remove key"
        onConfirm={handleRemove}
        onCancel={() => setConfirmingRemove(false)}
      >
        Ask and recommendations will go back to the shared key.
      </ConfirmDialog>
    </div>
  )
}

export default ApiKeyManager
