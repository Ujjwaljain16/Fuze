import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { BrowserRouter } from 'react-router'
import { ToastProvider } from '../../contexts/ToastContext'

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => ({ isAuthenticated: true, user: { id: 1, username: 'u' }, logout: vi.fn() }),
}))

vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal()
  return {
    ...actual,
    refreshTokenIfNeeded: vi.fn(() => Promise.resolve()),
    default: {
      get: vi.fn(() => Promise.resolve({ data: { unified_orchestrator_available: true } })),
      post: vi.fn(),
      defaults: { headers: { common: {} } },
      interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } },
    },
  }
})

const project = { type: 'project', id: 12, title: 'Notes app', description: '', technologies: 'pgvector' }
vi.mock('../../components/SmartContextSelector', () => ({
  default: ({ onSelect }) => <button onClick={() => onSelect(project)}>pick project</button>,
}))

import api from '../../services/api'
import Recommendations from '../../pages/Recommendations'

const openWithProject = async () => {
  render(
    <BrowserRouter>
      <ToastProvider>
        <Recommendations />
      </ToastProvider>
    </BrowserRouter>,
  )
  fireEvent.click(await screen.findByRole('button', { name: 'Select context' }))
  fireEvent.click(await screen.findByText('pick project'))
}

const rec = (id, title, extra = {}) => ({ id, title, url: `https://example.com/${id}`, reason: 'Covers it', ...extra })

describe('Recommendations page states', () => {
  beforeEach(() => vi.clearAllMocks())

  it('offers a retry when recommendations fail to load', async () => {
    api.post.mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce({ data: { recommendations: [rec(1, 'Index tuning')] } })
    await openWithProject()
    expect(await screen.findByText("Couldn't load recommendations")).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('link', { name: 'Index tuning' })).toBeInTheDocument()
  })

  it('says when nothing fits the chosen context', async () => {
    api.post.mockResolvedValue({ data: { recommendations: [] } })
    await openWithProject()
    expect(await screen.findByText('No saved pages fit this yet')).toBeInTheDocument()
  })

  it('folds weaker matches behind a toggle', async () => {
    api.post.mockResolvedValue({ data: { recommendations: [rec(1, 'Strong one'), rec(2, 'Weak one', { weak_match: true })] } })
    await openWithProject()
    expect(await screen.findByText('Strong one')).toBeInTheDocument()
    expect(screen.queryByText('Weak one')).not.toBeInTheDocument()
    fireEvent.click(screen.getByTestId('toggle-weak-matches'))
    await waitFor(() => expect(screen.getByText('Weak one')).toBeInTheDocument())
    expect(screen.getByTestId('weak-match-tag')).toBeInTheDocument()
  })
})
