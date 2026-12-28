import { describe, it, expect, vi, beforeEach } from 'vitest'
import { act, render, screen, fireEvent, waitFor } from '@testing-library/react'
import { BrowserRouter } from 'react-router'
import { ToastProvider } from '../../contexts/ToastContext'

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => ({ isAuthenticated: true, user: { username: 'ui_demo' }, logout: vi.fn() }),
}))

vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal()
  return {
    ...actual,
    default: {
      get: vi.fn(() => Promise.resolve({ data: { total_bookmarks: { value: 16 }, weekly_saves: { value: 3 }, success_rate: { value: 87.5 } } })),
      post: vi.fn(),
      defaults: { headers: { common: {} } },
      interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } },
    },
  }
})

import api from '../../services/api'
import SaveContent from '../../pages/SaveContent'

const renderPage = () =>
  render(
    <BrowserRouter>
      <ToastProvider>
        <SaveContent />
      </ToastProvider>
    </BrowserRouter>,
  )

describe('SaveContent page', () => {
  beforeEach(() => vi.clearAllMocks())

  it('shows the library figures from the server', async () => {
    renderPage()
    expect(await screen.findByText('16')).toBeInTheDocument()
    expect(screen.getByText('88%')).toBeInTheDocument()
  })

  it('saves the bookmark with the same fields as before and clears the form', async () => {
    api.post.mockImplementation((url) => Promise.resolve({ data: url === '/api/bookmarks' ? { id: 1 } : { isDuplicate: false } }))
    renderPage()
    fireEvent.change(screen.getByLabelText('URL'), { target: { value: 'https://example.com/a' } })
    fireEvent.change(screen.getByLabelText(/Tags/), { target: { value: ' react ' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save bookmark' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/api/bookmarks', {
      url: 'https://example.com/a', title: 'Untitled Bookmark', description: '', category: 'other', tags: 'react',
    }))
    expect(await screen.findByText('Bookmark saved')).toBeInTheDocument()
    expect(screen.getByLabelText('URL')).toHaveValue('')
  })

  it('fills in only the title from the page, leaving the notes to the user', async () => {
    api.post.mockImplementation((url) => Promise.resolve({ data: url === '/api/bookmarks/extract-url'
      ? { title: '12.3. Controlling Text Search', description: 'To implement full text searching there must be a function' }
      : { isDuplicate: false } }))
    renderPage()
    fireEvent.change(screen.getByLabelText('URL'), { target: { value: 'https://www.postgresql.org/docs/current/textsearch-controls.html' } })
    fireEvent.click(screen.getByRole('button', { name: 'Fill in from page' }))

    expect(await screen.findByDisplayValue('12.3. Controlling Text Search')).toBeInTheDocument()
    expect(screen.getByLabelText(/Notes/)).toHaveValue('')
  })

  it('says so when the page has no title to offer, and keeps the one that was typed', async () => {
    api.post.mockImplementation((url) => Promise.resolve({ data: url === '/api/bookmarks/extract-url'
      ? { title: '', success: false, message: 'Fuze reads and names Instagram posts after you save them' }
      : { isDuplicate: false } }))
    renderPage()
    fireEvent.change(screen.getByLabelText('URL'), { target: { value: 'https://www.instagram.com/reel/DT2e6CADS-D/' } })
    fireEvent.change(screen.getByLabelText(/Title/), { target: { value: 'My title' } })
    fireEvent.click(screen.getByRole('button', { name: 'Fill in from page' }))

    expect(await screen.findByText('Fuze reads and names Instagram posts after you save them')).toBeInTheDocument()
    expect(screen.getByLabelText(/Title/)).toHaveValue('My title')
  })

  it('ignores a slow answer about an address that has been changed since', async () => {
    const answers = {}
    api.post.mockImplementation((_, { url }) => new Promise((resolve) => { answers[url] = resolve }))
    renderPage()
    const type = async (url) => {
      fireEvent.change(screen.getByLabelText('URL'), { target: { value: url } })
      await waitFor(() => expect(answers[url]).toBeDefined(), { timeout: 3000 })
    }
    await type('https://example.com/saved')
    await type('https://example.com/new')
    await act(async () => answers['https://example.com/saved']({ data: { isDuplicate: true, existingBookmark: { title: 'Old copy' } } }))
    expect(screen.queryByText(/You already saved this page/)).not.toBeInTheDocument()
    expect(screen.getByText('Checking your library…')).toBeInTheDocument()

    await act(async () => answers['https://example.com/new']({ data: { isDuplicate: false } }))
    expect(screen.getByText('Not in your library yet.')).toBeInTheDocument()
    // Nor may that answer stay while another address is typed.
    fireEvent.change(screen.getByLabelText('URL'), { target: { value: 'https://example.com/third' } })
    expect(screen.queryByText('Not in your library yet.')).not.toBeInTheDocument()
  })

  it('says when the page is already in the library', async () => {
    api.post.mockResolvedValue({ data: { isDuplicate: true, existingBookmark: { url: 'https://example.com/a', title: 'Old copy' } } })
    renderPage()
    fireEvent.change(screen.getByLabelText('URL'), { target: { value: 'https://example.com/a' } })
    expect(await screen.findByRole('link', { name: 'Old copy' }, { timeout: 3000 })).toBeInTheDocument()
    expect(api.post).toHaveBeenCalledWith('/api/bookmarks/check-duplicate', { url: 'https://example.com/a' })
  })
})
