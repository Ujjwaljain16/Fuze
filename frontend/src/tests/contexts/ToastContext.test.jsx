import { describe, it, expect } from 'vitest'
import { render, screen, act } from '@testing-library/react'
import { ToastProvider, useToast } from '../../contexts/ToastContext'

let toast
const Grab = () => {
  toast = useToast()
  return null
}

describe('toasts', () => {
  it('shows one toast when the same message is reported twice at once', () => {
    render(<ToastProvider><Grab /></ToastProvider>)
    act(() => {
      toast.error('Network connection failed. Please check your internet and try again.')
      toast.error('Network connection failed. Please check your internet and try again.')
    })
    expect(screen.getAllByText(/Network connection failed/)).toHaveLength(1)
  })

  it('still shows different messages side by side', () => {
    render(<ToastProvider><Grab /></ToastProvider>)
    act(() => {
      toast.error('Could not save the bookmark.')
      toast.success('Bookmark deleted.')
    })
    expect(screen.getByText('Could not save the bookmark.')).toBeInTheDocument()
    expect(screen.getByText('Bookmark deleted.')).toBeInTheDocument()
  })
})
