import { useState, useEffect } from 'react'
import { Button } from './ui/Button'
import { buttonClass, cx, focusRing } from './ui/classes'
import { Dialog } from './ui/Dialog'

const STEPS = 3

/** keyStatus: whether the user has a key of their own, or null while nobody has said yet. */
const OnboardingModal = ({ onComplete, forceApiKey = false, keyStatus = null }) => {
  const [currentStep, setCurrentStep] = useState(keyStatus ? 2 : 1)
  const [hasApiKey, setHasApiKey] = useState(Boolean(keyStatus))
  const [loading, setLoading] = useState(keyStatus === null)
  const [dontShowAgain, setDontShowAgain] = useState(false)

  useEffect(() => {
    // The dashboard reports the key status, and the settings page announces a newly added key.
    const handleApiKeyAdded = () => {
      setHasApiKey(true)
      if (currentStep === 1) {
        setCurrentStep(2)
      }
    }

    const handleApiKeyStatus = (event) => {
      const hasKey = event.detail?.has_api_key || false
      setHasApiKey(hasKey)
      if (hasKey && currentStep === 1) {
        setCurrentStep(2)
      }
      setLoading(false)
    }

    window.addEventListener('apiKeyAdded', handleApiKeyAdded)
    window.addEventListener('apiKeyStatus', handleApiKeyStatus)
    return () => {
      window.removeEventListener('apiKeyAdded', handleApiKeyAdded)
      window.removeEventListener('apiKeyStatus', handleApiKeyStatus)
    }
  }, [currentStep])

  const handleSkip = () => {
    if (forceApiKey && !hasApiKey) {
      return
    }

    if (dontShowAgain) {
      localStorage.setItem('onboarding_completed', 'true')
    }
    onComplete()
  }

  const handleNext = () => {
    if (currentStep < STEPS) {
      setCurrentStep(currentStep + 1)
    } else {
      handleSkip()
    }
  }

  if (loading) {
    return null
  }

  const blocked = forceApiKey && !hasApiKey
  const link = cx('rounded-sm font-medium text-accent underline', focusRing)

  return (
    <Dialog
      open
      onClose={handleSkip}
      size="md"
      labelledBy="onboarding-title"
      title={forceApiKey ? 'Finish setting up' : 'Welcome to Fuze'}
      actions={(
        <div className="flex w-full flex-wrap items-center justify-between gap-3">
          <label className="flex items-center gap-2 text-small text-muted">
            <input
              type="checkbox"
              checked={dontShowAgain}
              onChange={(e) => setDontShowAgain(e.target.checked)}
              className="size-4 accent-accent"
            />
            Don&apos;t show this again
          </label>
          <div className="flex gap-2">
            {!forceApiKey && currentStep < STEPS && <Button variant="ghost" onClick={handleSkip}>Skip</Button>}
            {currentStep > 1 && <Button onClick={() => setCurrentStep(currentStep - 1)}>Back</Button>}
            <Button
              variant="primary"
              onClick={currentStep === STEPS ? handleSkip : handleNext}
              disabled={blocked && currentStep === STEPS}
            >
              {currentStep === STEPS ? (blocked ? 'Add a key first' : 'Get started') : 'Next'}
            </Button>
          </div>
        </div>
      )}
    >
      <p className="text-meta text-faint">Step {currentStep} of {STEPS}</p>

      {currentStep === 1 && (
        <section className="mt-2">
          <h3 className="text-body font-semibold text-ink">Your own Gemini key (optional)</h3>
          {forceApiKey ? (
            <p className="mt-1">This server needs your own Gemini key before you continue.</p>
          ) : (
            <p className="mt-1">
              Ask and recommendations work without it. Add your own key to use your own Gemini quota instead of the shared one.
            </p>
          )}
          {hasApiKey ? (
            <p className="mt-3 text-ink">Your key is set up.</p>
          ) : (
            <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2">
              <button
                type="button"
                className={buttonClass({ size: 'sm' })}
                onClick={() => {
                  window.location.href = '/profile?api_key_required=true'
                }}
              >
                Add a key in Settings
              </button>
              <a href="https://makersuite.google.com/app/apikey" target="_blank" rel="noopener noreferrer" className={link}>
                Get a free key from Google AI Studio
              </a>
            </div>
          )}
        </section>
      )}

      {currentStep === 2 && (
        <section className="mt-2">
          <h3 className="text-body font-semibold text-ink">Save from any page</h3>
          <p className="mt-1">The Chrome extension saves the page you are on in one click, without opening Fuze.</p>
          <a href="/extension/download" className={cx(buttonClass({ size: 'sm' }), 'mt-4')}>Install the extension</a>
        </section>
      )}

      {currentStep === 3 && (
        <section className="mt-2">
          <h3 className="text-body font-semibold text-ink">What you can do</h3>
          <ul className="mt-2 space-y-2">
            <li><span className="font-medium text-ink">Save pages.</span> Fuze reads each one and indexes it.</li>
            <li><span className="font-medium text-ink">Search by meaning.</span> Find a page even when you don&apos;t remember its words.</li>
            <li><span className="font-medium text-ink">Ask questions.</span> Answers come from your saved pages, with a source for each claim.</li>
            <li><span className="font-medium text-ink">Track projects.</span> Each project gets recommendations from what you saved.</li>
          </ul>
        </section>
      )}
    </Dialog>
  )
}

export default OnboardingModal
