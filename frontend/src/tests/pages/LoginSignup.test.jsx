/**
 * After a successful sign-up the user is signed in and sent where they were going (as a login does),
 * not dropped back on the login form to type the same password again.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter, Routes, Route } from 'react-router'
import Login from '../../pages/Login'
import { AuthProvider } from '../../contexts/AuthContext'
import { ToastProvider } from '../../contexts/ToastContext'
import api from '../../services/api'

vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal()
  return {
    ...actual,
    default: {
      post: vi.fn(),
      get: vi.fn(() => Promise.reject({ response: { status: 401 } })),
      defaults: { headers: { common: {} } },
      interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } },
    },
  }
})

const PASSWORD = 'Str0ng!Passw0rd'

const signUp = async (password = PASSWORD) => {
  const { container } = render(
    <MemoryRouter initialEntries={['/login?mode=signup&redirect=/projects']}>
      <ToastProvider>
        <AuthProvider>
          <Routes>
            <Route path="/login" element={<Login />} />
            <Route path="/projects" element={<p>projects page</p>} />
          </Routes>
        </AuthProvider>
      </ToastProvider>
    </MemoryRouter>
  )
  const field = (name) => container.querySelector(`input[name="${name}"]`)
  await waitFor(() => expect(field('confirmPassword')).toBeTruthy())
  for (const [name, value] of [['name', 'Ada'], ['username', 'ada'], ['email', 'ada@example.com'],
    ['password', password], ['confirmPassword', password]]) {
    fireEvent.change(field(name), { target: { value } })
  }
  fireEvent.submit(field('email').closest('form'))
}

describe('Sign-up', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
  })

  it('signs the new user in and sends them to the redirect target', async () => {
    api.post.mockImplementation((url) => url === '/api/auth/register'
      ? Promise.resolve({ status: 201, data: { message: 'User registered successfully' } })
      : Promise.resolve({ data: { user: { id: 7, username: 'ada' }, access_token: 'a1', refresh_token: 'r1' } }))

    await signUp()

    expect(await screen.findByText('projects page')).toBeInTheDocument()
    expect(api.post).toHaveBeenCalledWith('/api/auth/login', { email: 'ada@example.com', password: PASSWORD })
    expect(JSON.parse(localStorage.getItem('user'))).toMatchObject({ id: 7, refresh_token: 'r1' })
  })

  it('falls back to the login form if signing in right away fails', async () => {
    api.post.mockImplementation((url) => url === '/api/auth/register'
      ? Promise.resolve({ status: 201, data: { message: 'User registered successfully' } })
      : Promise.reject({ response: { status: 429, data: { message: 'Too many attempts' } } }))

    await signUp()

    expect(await screen.findByText(/account created/i)).toBeInTheDocument()
    expect(screen.queryByText('projects page')).not.toBeInTheDocument()
  })

  it('accepts the kind of password iPhones suggest, as the server does', async () => {
    api.post.mockResolvedValue({ data: { message: 'ok' } })
    await signUp('abcdef-ghijk1-lmnopq')
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/api/auth/register', expect.objectContaining({ password: 'abcdef-ghijk1-lmnopq' })))
  })
})
