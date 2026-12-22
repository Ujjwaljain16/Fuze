/**
 * The background session check that runs when the app opens must not toast "Network connection failed" on
 * the signed-out pages (/ and /login) when the API is unreachable or asleep. Errors from things the user does
 * still show.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor, fireEvent } from '@testing-library/react'
import { MemoryRouter, Routes, Route } from 'react-router'
import { AuthProvider, useAuth } from '../../contexts/AuthContext'
import { ToastProvider } from '../../contexts/ToastContext'
import Landing from '../../pages/Landing'
import Login from '../../pages/Login'
import api from '../../services/api'

vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal()
  return {
    ...actual,
    default: {
      get: vi.fn(),
      post: vi.fn(),
      defaults: { headers: { common: {} } },
      interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } },
    },
    initializeCSRF: vi.fn(() => Promise.resolve()),
  }
})

// What axios rejects with when the request never got an answer (offline, DNS, a sleeping server).
const networkError = () => Object.assign(new Error('Network Error'), { code: 'ERR_NETWORK', request: {} })

const RefreshButton = () => {
  const { refreshUser } = useAuth()
  return <button type="button" onClick={() => refreshUser()}>refresh</button>
}

const renderAt = (path) => render(
  <MemoryRouter initialEntries={[path]}>
    <ToastProvider>
      <AuthProvider>
        <Routes>
          <Route path="/" element={<Landing />} />
          <Route path="/login" element={<Login />} />
          <Route path="/action" element={<RefreshButton />} />
        </Routes>
      </AuthProvider>
    </ToastProvider>
  </MemoryRouter>
)

describe('background session check', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
    api.get.mockRejectedValue(networkError())
  })

  it.each(['/', '/login'])('shows no network error toast on %s when the check fails', async (path) => {
    renderAt(path)
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/api/profile'))
    await new Promise((resolve) => setTimeout(resolve, 50))   // let a toast render if one is coming
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('still shows the error when the user asks for the profile', async () => {
    renderAt('/action')
    await waitFor(() => expect(api.get).toHaveBeenCalled())
    fireEvent.click(screen.getByRole('button', { name: 'refresh' }))
    expect(await screen.findByRole('alert')).toBeInTheDocument()
  })
})
