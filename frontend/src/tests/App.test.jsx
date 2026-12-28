/** The whole app with its real routes: only the API is replaced. */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { act, render, screen, fireEvent, waitFor } from '@testing-library/react'

vi.mock('../services/api', async (importOriginal) => {
  const actual = await importOriginal()
  return {
    ...actual,
    default: {
      get: vi.fn(),
      post: vi.fn(),
      put: vi.fn(),
      delete: vi.fn(),
      defaults: { headers: { common: {} } },
      interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } },
    },
  }
})

import api from '../services/api'
import App from '../App'
import { AuthProvider } from '../contexts/AuthContext'
import { ToastProvider } from '../contexts/ToastContext'

const USER = { id: 1, username: 'ada', email: 'ada@example.com' }
const PAGE = 'https://example.com/docker'
const SHARED = `/share?${new URLSearchParams({ title: 'Docker', text: `Read this ${PAGE}` })}`

const openApp = (path) => {
  window.history.pushState({}, '', path)
  return render(<ToastProvider><AuthProvider><App /></AuthProvider></ToastProvider>)
}
const signedIn = () => localStorage.setItem('user', JSON.stringify({ ...USER, token: 'a1' }))
const saved = () => api.post.mock.calls.find(([url]) => url.endsWith('/quick-save'))?.[1]

describe('App', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
    api.get.mockImplementation((url) => {
      if (url === '/api/bookmarks') return Promise.resolve({ data: { bookmarks: [], total: 0, pages: 1 } })
      if (url === '/api/profile' && !localStorage.getItem('user')) return Promise.reject({ response: { status: 401 } })
      return Promise.resolve({ data: {} })
    })
    api.post.mockImplementation((url) => {
      if (url === '/api/auth/login') return Promise.resolve({ data: { user: USER, access_token: 'a1', refresh_token: 'r1' } })
      if (url === '/api/bookmarks/quick-save') return Promise.resolve({ data: { bookmark: { id: 9 } } })
      return Promise.resolve({ data: {} })
    })
  })
  afterEach(() => vi.restoreAllMocks())

  describe('the setup guide', () => {
    const openDashboard = (hasKey) => {
      const answers = api.get.getMockImplementation()
      api.get.mockImplementation((url) => (url === '/api/dashboard/summary'
        ? Promise.resolve({ data: { apiKeyStatus: { has_api_key: hasKey } } })
        : answers(url)))
      signedIn()
      openApp('/dashboard')
    }

    it('welcomes a new user the first time the dashboard opens', async () => {
      openDashboard(false)
      const guide = await screen.findByRole('dialog', { name: 'Welcome to Fuze' }, { timeout: 5000 })
      expect(screen.getByText('Step 1 of 3')).toBeInTheDocument()

      // Closed, it stays closed when the dashboard opens again.
      fireEvent(guide, new Event('cancel', { cancelable: true })) // what Escape does to a <dialog>
      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
      act(() => { window.dispatchEvent(new CustomEvent('apiKeyStatus', { detail: { has_api_key: false } })) })
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    })

    it('starts after the key step when it is asked for by someone who has a key', async () => {
      localStorage.setItem('show_onboarding', 'true')
      localStorage.setItem('onboarding_completed', 'true')
      openDashboard(true)
      expect(await screen.findByText('Step 2 of 3', {}, { timeout: 5000 })).toBeInTheDocument()
    })
  })

  describe('a page shared from another app', () => {
    const back = () => vi.spyOn(window.history, 'back').mockImplementation(() => {})
    const save = async () => {
      fireEvent.click(await screen.findByRole('button', { name: 'Save bookmark' }))
      await waitFor(() => expect(saved()).toMatchObject({ url: PAGE, description: 'Read this' }))
    }

    it('returns to that app after it is saved', async () => {
      signedIn()
      const goBack = back()
      openApp(SHARED)
      await save()
      expect(await screen.findByText(/Taking you back/)).toBeInTheDocument()
      await waitFor(() => expect(goBack).toHaveBeenCalled(), { timeout: 3000 })
      expect(window.location.pathname).toBe('/share')
    })

    it('shows the bookmarks after it is saved, when the user had to log in first', async () => {
      const goBack = back()
      openApp(SHARED)
      const password = await screen.findByLabelText('Password')
      expect(window.location.pathname).toBe('/login')
      const pages = window.history.length

      fireEvent.change(screen.getByLabelText(/email or username/i), { target: { value: USER.email } })
      fireEvent.change(password, { target: { value: 'Str0ngPassw0rd' } })
      fireEvent.submit(password.closest('form'))
      await save()
      // Login leaves no entry behind, or "back" would land on it and be sent on to the empty share form.
      expect(window.history.length).toBe(pages)

      expect(await screen.findByText(/Opening your bookmarks/)).toBeInTheDocument()
      expect(await screen.findByRole('heading', { name: 'Bookmarks' }, { timeout: 5000 })).toBeInTheDocument()
      expect(window.location.pathname).toBe('/bookmarks')
      expect(goBack).not.toHaveBeenCalled()
    })
  })
})
