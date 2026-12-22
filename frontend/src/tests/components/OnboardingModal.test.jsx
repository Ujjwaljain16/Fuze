import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, act } from '@testing-library/react'
import OnboardingModal from '../../components/OnboardingModal'

const announceKey = (has) => act(() => {
  window.dispatchEvent(new CustomEvent('apiKeyStatus', { detail: { has_api_key: has } }))
})

describe('Onboarding modal', () => {
  beforeEach(() => localStorage.clear())

  it('waits for the key status before showing', () => {
    render(<OnboardingModal onComplete={vi.fn()} />)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    announceKey(false)
    expect(screen.getByRole('dialog', { name: 'Welcome to Fuze' })).toBeInTheDocument()
    expect(screen.getByText(/Ask and recommendations work without it/)).toBeInTheDocument()
  })

  it('moves past the key step when a key is added', () => {
    render(<OnboardingModal onComplete={vi.fn()} />)
    announceKey(false)
    expect(screen.getByText('Step 1 of 3')).toBeInTheDocument()
    act(() => { window.dispatchEvent(new CustomEvent('apiKeyAdded')) })
    expect(screen.getByText('Step 2 of 3')).toBeInTheDocument()
  })

  it('remembers "don\'t show this again" when finished', () => {
    const onComplete = vi.fn()
    render(<OnboardingModal onComplete={onComplete} />)
    announceKey(true)
    fireEvent.click(screen.getByLabelText("Don't show this again"))
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    fireEvent.click(screen.getByRole('button', { name: 'Get started' }))
    expect(onComplete).toHaveBeenCalled()
    expect(localStorage.getItem('onboarding_completed')).toBe('true')
  })

  it('cannot be finished without a key when one is required', () => {
    const onComplete = vi.fn()
    render(<OnboardingModal onComplete={onComplete} forceApiKey />)
    announceKey(false)
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    expect(screen.getByRole('button', { name: 'Add a key first' })).toBeDisabled()
    expect(onComplete).not.toHaveBeenCalled()
  })
})
