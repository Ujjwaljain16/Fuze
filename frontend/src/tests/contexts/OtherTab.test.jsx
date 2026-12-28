/** Two tabs share one session in localStorage: signing out or switching accounts in one must reach the other. */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, act } from '@testing-library/react'
import { AuthProvider, useAuth } from '../../contexts/AuthContext'
import { ToastProvider } from '../../contexts/ToastContext'

vi.mock('../../services/api', async (importOriginal) => ({
  ...(await importOriginal()),
  default: { get: vi.fn(() => Promise.resolve({ data: {} })), post: vi.fn(() => Promise.resolve({ data: {} })) },
}))

import api from '../../services/api'

const ADA = { id: 1, username: 'ada', token: 'a1', refresh_token: 'r1' }
const BOB = { id: 2, username: 'bob', token: 'b1', refresh_token: 'r9' }

const Page = () => {
  const { user, isAuthenticated } = useAuth()
  return isAuthenticated ? <><p>Signed in as {user.username}</p><input aria-label="Note" /></> : <p>Signed out</p>
}

const otherTabStores = (user) => act(() => {
  if (user) localStorage.setItem('user', JSON.stringify(user))
  else localStorage.removeItem('user')
  window.dispatchEvent(new StorageEvent('storage', { key: 'user' }))
})

describe('when another tab changes the session', () => {
  let reload

  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.setItem('user', JSON.stringify(ADA))
    // jsdom does not let window.location.reload be replaced, only what it calls.
    const [impl] = Object.getOwnPropertySymbols(window.location).map((s) => window.location[s]).filter((v) => v?.reload)
    reload = vi.spyOn(impl, 'reload').mockImplementation(() => {})
    render(<ToastProvider><AuthProvider><Page /></AuthProvider></ToastProvider>)
    fireEvent.change(screen.getByLabelText('Note'), { target: { value: 'half typed' } })
  })
  afterEach(() => vi.restoreAllMocks())

  it('signs out here too, without ending the session a second time', () => {
    otherTabStores(null)
    expect(screen.getByText('Signed out')).toBeInTheDocument()
    expect(api.post).not.toHaveBeenCalledWith('/api/auth/logout', expect.anything(), expect.anything())
  })

  it('loads the page again when another account signed in', () => {
    otherTabStores(BOB)
    expect(reload).toHaveBeenCalledTimes(1)
  })

  it('follows a sign-in after a sign-out', () => {
    otherTabStores(null)
    otherTabStores(BOB)
    expect(screen.getByText('Signed in as bob')).toBeInTheDocument()
    expect(reload).not.toHaveBeenCalled()
  })

  it('leaves the page alone when only the tokens or the profile changed', () => {
    otherTabStores({ ...ADA, token: 'a2', refresh_token: 'r2', technology_interests: 'Go' })
    act(() => { window.dispatchEvent(new StorageEvent('storage', { key: 'fuze_context_data' })) })
    expect(screen.getByLabelText('Note')).toHaveValue('half typed')
    expect(reload).not.toHaveBeenCalled()
  })
})
