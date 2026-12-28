import { useState, useEffect } from 'react'
import { useNavigate } from 'react-router'
import { useAuth } from '../contexts/AuthContext'
import { useToast } from '../contexts/ToastContext'
import api from '../services/api'
import ProfileForm from '../components/ProfileForm'
import PasswordForm from '../components/PasswordForm'
import ApiKeyManager from '../components/ApiKeyManager'
import ConnectedAccounts from '../components/ConnectedAccounts'
import AccountData from '../components/AccountData'
import { Button } from '../components/ui/Button'
import { EmptyState } from '../components/ui/States'

function Section({ id, title, children }) {
  return (
    <section aria-labelledby={id} className="border-t border-rule pt-6">
      <h2 id={id} className="mb-3 text-title font-semibold text-ink">{title}</h2>
      {children}
    </section>
  )
}

const Profile = () => {
  const { isAuthenticated, user, refreshUser } = useAuth()
  const { success, error } = useToast()
  const navigate = useNavigate()
  const [loading, setLoading] = useState(false)
  const [showPassword, setShowPassword] = useState(false)
  const [formData, setFormData] = useState({
    username: '',
    technology_interests: '',
    current_password: '',
    new_password: '',
    confirm_password: '',
  })

  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    if (params.get('google') === 'connected') {
      success('Google account connected')
      window.history.replaceState({}, document.title, '/profile')
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // The sign-in response and a session stored by an older version carry only id, username and email. Fetch the
  // full profile (member since, interests) when the page opens.
  useEffect(() => {
    if (isAuthenticated && refreshUser) refreshUser()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isAuthenticated])

  useEffect(() => {
    if (isAuthenticated && user) {
      setFormData(prev => ({
        ...prev,
        username: user.username || '',
        technology_interests: user.technology_interests || ''
      }))
    }
  }, [isAuthenticated, user])

  const handleInputChange = (e) => {
    const { name, value } = e.target
    setFormData(prev => ({
      ...prev,
      [name]: value
    }))
  }

  const handleProfileUpdate = async (e) => {
    e.preventDefault()
    
    if (!formData.username.trim()) {
      error('Username is required')
      return
    }

    setLoading(true)
    try {
      const updateData = {
        username: formData.username.trim(),
        technology_interests: formData.technology_interests.trim()
      }

      // One request saves both fields; the server treats the caller's own username as available.
      const response = await api.put('/api/profile', updateData)

      if (response.data) {
        if (refreshUser) await refreshUser()
        success('Profile updated successfully!')
      }
    } catch (err) {
      console.error('Error updating profile:', err)
      if (err.response?.data?.message) {
        error(err.response.data.message)
      } else {
        error('Failed to update profile. Please try again.')
      }
    } finally {
      setLoading(false)
    }
  }

  const handlePasswordChange = async (e) => {
    e.preventDefault()
    
    const hasPassword = user?.has_password !== false
    if ((hasPassword && !formData.current_password) || !formData.new_password || !formData.confirm_password) {
      error('All password fields are required')
      return
    }

    if (formData.new_password !== formData.confirm_password) {
      error('New passwords do not match')
      return
    }

    if (formData.new_password.length < 8 || !/[A-Za-z]/.test(formData.new_password) || !/[0-9]/.test(formData.new_password)) {
      error('New password must be at least 8 characters and include a letter and a number')
      return
    }

    setLoading(true)
    try {
      const passwordData = {
        ...(hasPassword ? { current_password: formData.current_password } : {}),
        new_password: formData.new_password
      }

      // Use auth endpoint to set/change password (works for OAuth users without current password)
      const response = await api.post('/api/auth/set-password', passwordData)
      
      if (response.data) {
        success('Password changed successfully!')
        setFormData(prev => ({
          ...prev,
          current_password: '',
          new_password: '',
          confirm_password: ''
        }))
        // From now on the page must ask for the current password.
        if (!hasPassword && refreshUser) await refreshUser()
      }
    } catch (err) {
      console.error('Error changing password:', err)
      if (err.response?.data?.message) {
        error(err.response.data.message)
      } else {
        error('Failed to change password. Please try again.')
      }
    } finally {
      setLoading(false)
    }
  }

  if (!isAuthenticated) {
    return (
      <div className="page min-h-screen px-4 py-10 md:px-10">
        <EmptyState title="Log in to see your settings" actions={<Button variant="primary" onClick={() => navigate('/login')}>Log in</Button>} />
      </div>
    )
  }

  const hasPassword = user?.has_password !== false
  const account = [
    ['Username', user?.username || '—'],
    ['Email', user?.email || '—'],
    ['Member Since', user?.created_at ? new Date(user.created_at).toLocaleDateString() : 'N/A'],
  ]

  return (
    <div className="page min-h-screen px-4 pb-16 pt-5 md:px-10 md:pt-8">
      <div className="mx-auto max-w-[760px] space-y-10">
        <header>
          <h1 className="text-heading font-semibold tracking-[-0.01em] text-ink">Settings</h1>
          <dl className="mt-3 grid max-w-[480px] grid-cols-[auto_1fr] gap-x-6 gap-y-1 text-small">
            {account.map(([label, value]) => (
              <div key={label} className="contents">
                <dt className="text-muted">{label}</dt>
                <dd className="min-w-0 truncate text-ink">{value}</dd>
              </div>
            ))}
          </dl>
        </header>

        <Section id="profile-heading" title="Profile">
          <ProfileForm
            formData={formData}
            onInputChange={handleInputChange}
            onSubmit={handleProfileUpdate}
            currentUsername={user?.username}
            loading={loading}
          />
        </Section>

        <Section id="password-heading" title={hasPassword ? 'Password' : 'Set a password'}>
          <PasswordForm
            formData={formData}
            onInputChange={handleInputChange}
            onSubmit={handlePasswordChange}
            loading={loading}
            showPassword={showPassword}
            setShowPassword={setShowPassword}
            hasPassword={hasPassword}
          />
        </Section>

        <Section id="gemini-heading" title="Your own Gemini key (optional)">
          <ApiKeyManager />
        </Section>

        <Section id="google-heading" title="Google sign-in">
          <ConnectedAccounts />
        </Section>

        <div className="border-t border-rule pt-6">
          <AccountData hasPassword={hasPassword} />
        </div>
      </div>
    </div>
  )
}

export default Profile
