import { useEffect, useState } from 'react'
import { checkUsernameAvailability } from '../services/api'
import { Button } from './ui/Button'
import { FormField, TextAreaField, TextField } from './ui/Field'

const ProfileForm = ({ formData, onInputChange, onSubmit, loading, currentUsername }) => {
  const [usernameStatus, setUsernameStatus] = useState({ checking: false, available: null, suggestions: [], error: null })

  useEffect(() => {
    let mounted = true
    const username = (formData.username || '').trim()
    // Nothing to check for an empty name, or for the name this account already has (it would report its
    // own name as taken and block saving).
    if (!username || username.toLowerCase() === (currentUsername || '').trim().toLowerCase()) {
      setUsernameStatus({ checking: false, available: null, suggestions: [], error: null })
      return
    }
    setUsernameStatus((prev) => ({ ...prev, checking: true, error: null }))
    const timeout = setTimeout(async () => {
      try {
        const res = await checkUsernameAvailability(username)
        if (!mounted) return
        // A failed check (network, rate limit) is "unknown", not "taken": the server decides when saving.
        setUsernameStatus({ checking: false, available: res.error ? null : !!res.available, suggestions: res.suggestions || [], error: res.error || null })
      } catch {
        if (!mounted) return
        setUsernameStatus({ checking: false, available: null, suggestions: [], error: 'Failed to check username' })
      }
    }, 450)
    return () => {
      mounted = false
      clearTimeout(timeout)
    }
  }, [formData.username, currentUsername])

  const isUsernameTaken = usernameStatus.available === false

  return (
    <form onSubmit={onSubmit} className="max-w-[560px] space-y-5">
      <FormField label="Username" htmlFor="profile-username">
        <TextField
          id="profile-username"
          name="username"
          value={formData.username}
          onChange={onInputChange}
          required
          aria-invalid={isUsernameTaken ? 'true' : undefined}
          aria-describedby={isUsernameTaken ? 'profile-username-error' : undefined}
        />
        {isUsernameTaken && (
          <p id="profile-username-error" className="mt-1 text-small text-danger">
            {`That username is taken.${usernameStatus.suggestions.length ? ` Try: ${usernameStatus.suggestions.join(', ')}` : ''}`}
          </p>
        )}
      </FormField>

      <FormField
        label="Technology interests"
        htmlFor="profile-interests"
        hint="General recommendations search for these. Separate them with commas."
      >
        <TextAreaField
          id="profile-interests"
          name="technology_interests"
          rows={3}
          value={formData.technology_interests}
          onChange={onInputChange}
          placeholder="React, Python, machine learning"
        />
      </FormField>

      <Button type="submit" variant="primary" disabled={loading || isUsernameTaken}>
        {loading ? 'Updating…' : 'Update profile'}
      </Button>
    </form>
  )
}

export default ProfileForm
