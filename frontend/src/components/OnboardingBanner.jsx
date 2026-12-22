import { useState, useEffect } from 'react'
import { X, Key, Download } from 'lucide-react'
import { Button, IconButton } from './ui/Button'
import { buttonClass } from './ui/classes'
import { useAuth } from '../contexts/AuthContext'
import { useNavigate } from 'react-router'

const OnboardingBanner = () => {
  const { isAuthenticated } = useAuth()
  const navigate = useNavigate()
  const [hasApiKey, setHasApiKey] = useState(false)
  const [hasExtension, setHasExtension] = useState(false)
  const [loading, setLoading] = useState(true)
  const [dismissed, setDismissed] = useState(false)

  // Listen for API key status from dashboard and API key added events
  useEffect(() => {
    if (!isAuthenticated) return
    
    const handleApiKeyAdded = () => {
      setHasApiKey(true)
      checkExtensionStatus()
    }
    
    const handleApiKeyStatus = (event) => {
      setHasApiKey(event.detail?.has_api_key || false)
      checkExtensionStatus()
      setLoading(false)
    }
    
    window.addEventListener('apiKeyAdded', handleApiKeyAdded)
    window.addEventListener('apiKeyStatus', handleApiKeyStatus)
    return () => {
      window.removeEventListener('apiKeyAdded', handleApiKeyAdded)
      window.removeEventListener('apiKeyStatus', handleApiKeyStatus)
    }
  }, [isAuthenticated])

  const checkExtensionStatus = () => {
    // Check if extension is installed (this would need to be implemented)
    // For now, we'll check localStorage or a flag
    const extensionInstalled = localStorage.getItem('extension_installed') === 'true'
    setHasExtension(extensionInstalled)
  }

  const handleDismiss = () => {
    setDismissed(true)
    localStorage.setItem('onboarding_banner_dismissed', 'true')
  }

  if (loading || dismissed || !isAuthenticated) {
    return null
  }

  // Check if user dismissed banner
  if (localStorage.getItem('onboarding_banner_dismissed') === 'true') {
    return null
  }

  // Show banner if API key or extension is missing
  if (hasApiKey && hasExtension) {
    return null
  }

  const showGuide = () => {
    localStorage.setItem('show_onboarding', 'true')
    localStorage.removeItem('onboarding_completed')
    // Dispatch event to trigger onboarding modal
    window.dispatchEvent(new CustomEvent('showOnboarding'))
    // Also reload to ensure modal shows
    window.location.reload()
  }

  return (
    <section aria-labelledby="setup-heading" className="relative rounded-md border border-rule bg-rail px-4 py-3 pr-12">
      <h2 id="setup-heading" className="text-body font-semibold text-ink">Finish setting up</h2>
      <div className="mt-1 max-w-[68ch] space-y-1 text-small text-muted">
        {!hasExtension && <p>Install the browser extension to save pages while you read them.</p>}
        {!hasApiKey && (
          <p>Optional: add your own Gemini key to use your own quota instead of the shared one. Ask and recommendations work without it.</p>
        )}
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        {!hasExtension && (
          <a href="/extension/download" className={buttonClass({ variant: 'primary', size: 'sm' })}>
            <Download aria-hidden="true" className="size-4" />
            Install the extension
          </a>
        )}
        {!hasApiKey && (
          <Button size="sm" icon={Key} onClick={() => navigate('/profile')}>Add a Gemini key</Button>
        )}
        <Button size="sm" variant="ghost" onClick={showGuide}>Show setup guide</Button>
      </div>
      <IconButton icon={X} label="Dismiss" size="sm" onClick={handleDismiss} className="absolute right-2 top-2" />
    </section>
  )
}

export default OnboardingBanner


