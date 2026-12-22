import { Navigate, useLocation } from 'react-router'
import { useAuth } from '../contexts/AuthContext'
import { useState, useEffect } from 'react'
import Loader from './Loader'
import { buttonClass, cx } from './ui/classes'

const ProtectedRoute = ({ children }) => {
  const { isAuthenticated, loading } = useAuth()
  const location = useLocation()
  const [hasApiKey, setHasApiKey] = useState(null)

  // Listen for API key status from dashboard or API key added event
  useEffect(() => {
    const handleApiKeyAdded = () => {
      setHasApiKey(true)
    }

    const handleApiKeyStatus = (event) => {
      setHasApiKey(event.detail?.has_api_key || false)
    }

    window.addEventListener('apiKeyAdded', handleApiKeyAdded)
    window.addEventListener('apiKeyStatus', handleApiKeyStatus)
    return () => {
      window.removeEventListener('apiKeyAdded', handleApiKeyAdded)
      window.removeEventListener('apiKeyStatus', handleApiKeyStatus)
    }
  }, [])

  // Don't show fullScreen loader here - let individual pages handle their own loading states
  if (loading) {
    return <Loader fullScreen={true} message="Checking your session..." size="large" variant="full" />
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" replace />
  }
  
  // If we haven't checked API key status yet (null), render children
  // Dashboard will emit apiKeyStatus event after loading
  if (hasApiKey === null) {
    return children
  }

  // If user is authenticated but doesn't have API key
  if (hasApiKey === false) {
    // Allow access to profile page so they can set up API key
    if (location.pathname === '/profile') {
      return children
    }

    // For all other pages, redirect directly to profile with a message
    return (
      <div className="fixed inset-0 z-50 flex items-center justify-center bg-canvas px-4">
        <div className="max-w-[400px]" role="alert">
          <h2 className="text-title font-semibold text-ink">Add a Gemini key to continue</h2>
          <p className="mt-2 text-body text-muted">
            This account has no Gemini key yet. You can get a free one from Google AI Studio and add it in Settings.
          </p>
          <button
            type="button"
            onClick={() => window.location.href = '/profile?api_key_required=true'}
            className={cx(buttonClass({ variant: 'primary' }), 'mt-5')}
          >
            Add a key in Settings
          </button>
        </div>
      </div>
    )
  }

  return children
}

export default ProtectedRoute 