import { describe, it, expect } from 'vitest'
import { act, render, screen } from '@testing-library/react'
import UpdateNotice from '../../components/UpdateNotice'
import { ToastProvider } from '../../contexts/ToastContext'

describe('UpdateNotice', () => {
  it('offers a reload when a new version is ready, once', () => {
    render(<ToastProvider><UpdateNotice /></ToastProvider>)
    expect(screen.queryByRole('button', { name: 'Reload' })).toBeNull()
    act(() => {
      window.dispatchEvent(new Event('fuzeUpdateReady'))
      window.dispatchEvent(new Event('fuzeUpdateReady'))
    })
    expect(screen.getAllByRole('button', { name: 'Reload' })).toHaveLength(1)
    expect(screen.getByRole('status')).toHaveTextContent('A new version of Fuze is ready.')
  })
})
