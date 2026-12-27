/**
 * Unit tests for ProtectedRoute component
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { act, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import ProtectedRoute from '../../components/ProtectedRoute'
import { AuthProvider } from '../../contexts/AuthContext'
import { ToastProvider } from '../../contexts/ToastContext'
import api from '../../services/api'

// Mock API
vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal()
  return {
    ...actual,
    default: {
      get: vi.fn(() => Promise.resolve({ data: {} })),
      post: vi.fn(() => Promise.resolve({ data: {} })),
      defaults: {
        headers: {
          common: {}
        }
      },
      interceptors: {
        request: { use: vi.fn() },
        response: { use: vi.fn() }
      }
    },
  }
})

const TestComponent = () => <div>Protected Content</div>

describe('ProtectedRoute', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
    
    // Mock API calls FIRST
    api.get.mockImplementation((url) => {
      if (url === '/api/profile') {
        return Promise.resolve({
          data: { id: 1, email: 'test@example.com', username: 'testuser', name: 'Test User' }
        })
      }
      if (url === '/api/user/api-key/status') {
        return Promise.resolve({
          data: { has_api_key: true }
        })
      }
      return Promise.reject(new Error('Unknown endpoint'))
    })
  })

  it('renders children when authenticated', async () => {
    // AuthContext will call /api/profile which is mocked to succeed in beforeEach
    render(
      <MemoryRouter>
        <ToastProvider>
          <AuthProvider>
            <ProtectedRoute>
              <TestComponent />
            </ProtectedRoute>
          </AuthProvider>
        </ToastProvider>
      </MemoryRouter>
    )
    
    // Wait for content to appear (this will happen after auth and API key checks)
    await waitFor(() => {
      const content = screen.queryByText('Protected Content')
      expect(content).toBeTruthy()
    }, { timeout: 15000 })
  })

  it('redirects to login when not authenticated', () => {
    // Mock profile to fail with 401
    api.get.mockImplementationOnce(() => Promise.reject({
      response: { status: 401, data: { message: 'Unauthorized' } }
    }))
    
    render(
      <MemoryRouter initialEntries={['/dashboard']}>
        <ToastProvider>
          <AuthProvider>
            <ProtectedRoute>
              <TestComponent />
            </ProtectedRoute>
          </AuthProvider>
        </ToastProvider>
      </MemoryRouter>
    )
    
    // Should redirect to login (component won't render)
    expect(screen.queryByText('Protected Content')).not.toBeInTheDocument()
  })

  it('does not lock out a user who has no Gemini key of their own', async () => {
    render(
      <MemoryRouter initialEntries={['/dashboard']}>
        <ToastProvider>
          <AuthProvider>
            <ProtectedRoute>
              <TestComponent />
            </ProtectedRoute>
          </AuthProvider>
        </ToastProvider>
      </MemoryRouter>
    )
    await screen.findByText('Protected Content')
    // What the dashboard reports for every new account.
    act(() => { window.dispatchEvent(new CustomEvent('apiKeyStatus', { detail: { has_api_key: false } })) })
    expect(screen.getByText('Protected Content')).toBeInTheDocument()
  })

  it('remembers where a signed-out user was going', async () => {
    api.get.mockRejectedValue({ response: { status: 401, data: {} } })
    const Where = () => { const l = useLocation(); return <p>{l.pathname + l.search}</p> }
    render(
      <MemoryRouter initialEntries={['/projects/5?tab=tasks']}>
        <ToastProvider>
          <AuthProvider>
            <Routes>
              <Route path="/login" element={<Where />} />
              <Route path="*" element={<ProtectedRoute><TestComponent /></ProtectedRoute>} />
            </Routes>
          </AuthProvider>
        </ToastProvider>
      </MemoryRouter>
    )
    expect(await screen.findByText('/login?redirect=%2Fprojects%2F5%3Ftab%3Dtasks')).toBeInTheDocument()
  })
})
