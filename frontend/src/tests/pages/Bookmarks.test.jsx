/**
 * Bookmarks page: the list, filters, paging, delete (one and all, each behind a confirm) and search by meaning
 * use the same API calls as before the redesign; results show no match percentage and mark matching sentences.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { act, render, screen, fireEvent, waitFor, within } from '@testing-library/react'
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
      get: vi.fn(),
      post: vi.fn(),
      put: vi.fn(),
      delete: vi.fn(() => Promise.resolve({ data: {} })),
      defaults: { headers: { common: {} } },
      interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } },
    },
  }
})

import api from '../../services/api'
import Bookmarks from '../../pages/Bookmarks'

const bookmark = (id, title, extra = {}) => ({
  id,
  title,
  url: `https://example.com/${id}`,
  category: 'programming',
  saved_at: '2026-12-20T10:00:00Z',
  has_content: true,
  scrape_status: 'COMPLETED',
  ...extra,
})

const page = (bookmarks, { total = bookmarks.length, pages = 1 } = {}) => ({ data: { bookmarks, total, pages } })

const renderPage = () =>
  render(
    <BrowserRouter>
      <ToastProvider>
        <Bookmarks />
      </ToastProvider>
    </BrowserRouter>,
  )

describe('Bookmarks page', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    api.get.mockResolvedValue(page([bookmark(1, 'Write-ahead logging'), bookmark(2, 'Okapi BM25')], { total: 12, pages: 2 }))
  })

  it('loads the first page of ten and shows the count', async () => {
    renderPage()
    expect(await screen.findByText('Write-ahead logging')).toBeInTheDocument()
    expect(api.get).toHaveBeenCalledWith('/api/bookmarks', { params: { page: 1, per_page: 10 } })
    expect(screen.getByText('12 saved')).toBeInTheDocument()
    expect(screen.getByText('Page 1 of 2')).toBeInTheDocument()
  })

  it('ignores an answer that arrives after a newer one', async () => {
    renderPage()
    await screen.findByText('Write-ahead logging')
    let answerPage2
    api.get.mockReturnValueOnce(new Promise((resolve) => { answerPage2 = resolve }))
    fireEvent.click(screen.getByRole('button', { name: /next/i }))
    await waitFor(() => expect(api.get).toHaveBeenCalledTimes(2))
    api.get.mockResolvedValueOnce(page([bookmark(1, 'Write-ahead logging')], { total: 12, pages: 2 }))
    fireEvent.click(screen.getByRole('button', { name: /previous/i }))
    await waitFor(() => expect(api.get).toHaveBeenCalledTimes(3))

    await act(async () => answerPage2(page([bookmark(9, 'Late page two')], { total: 12, pages: 2 })))
    expect(screen.queryByText('Late page two')).not.toBeInTheDocument()
    expect(await screen.findByText('Write-ahead logging')).toBeInTheDocument()
  })

  it('has no grid view toggle', async () => {
    renderPage()
    await screen.findByText('Write-ahead logging')
    expect(screen.queryByRole('button', { name: /grid/i })).not.toBeInTheDocument()
  })

  it('pages forward', async () => {
    renderPage()
    await screen.findByText('Write-ahead logging')
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    await waitFor(() => expect(api.get).toHaveBeenLastCalledWith('/api/bookmarks', { params: { page: 2, per_page: 10 } }))
  })

  it('filters by category', async () => {
    renderPage()
    await screen.findByText('Write-ahead logging')
    fireEvent.change(screen.getByRole('combobox', { name: 'Category' }), { target: { value: 'research' } })
    await waitFor(() =>
      expect(api.get).toHaveBeenLastCalledWith('/api/bookmarks', { params: { page: 1, per_page: 10, category: 'research' } }),
    )
  })

  it('starts a category from its first page', async () => {
    renderPage()
    await screen.findByText('Write-ahead logging')
    fireEvent.click(screen.getByRole('button', { name: /next/i }))
    await waitFor(() => expect(api.get).toHaveBeenLastCalledWith('/api/bookmarks', { params: { page: 2, per_page: 10 } }))
    fireEvent.change(screen.getByLabelText('Category'), { target: { value: 'programming' } })
    await waitFor(() => expect(api.get).toHaveBeenLastCalledWith('/api/bookmarks', { params: { page: 1, per_page: 10, category: 'programming' } }))
  })

  it('filters by words after the user stops typing', async () => {
    renderPage()
    await screen.findByText('Write-ahead logging')
    fireEvent.change(screen.getByRole('searchbox', { name: /search bookmarks by words/i }), { target: { value: 'wal' } })
    await waitFor(
      () => expect(api.get).toHaveBeenLastCalledWith('/api/bookmarks', { params: { page: 1, per_page: 10, search: 'wal' } }),
      { timeout: 2000 },
    )
  })

  it('never labels the previous total as matches while a words search is loading', async () => {
    renderPage()
    expect(await screen.findByText('12 saved')).toBeInTheDocument()
    let answer
    api.get.mockReturnValueOnce(new Promise((resolve) => { answer = resolve }))
    fireEvent.change(screen.getByRole('searchbox', { name: /search bookmarks by words/i }), { target: { value: 'wal' } })
    await waitFor(() => expect(api.get).toHaveBeenCalledTimes(2), { timeout: 2000 })

    expect(screen.queryByText('12 matches')).not.toBeInTheDocument()
    await act(async () => answer(page([bookmark(1, 'Write-ahead logging')], { total: 1 })))
    expect(await screen.findByText('1 match')).toBeInTheDocument()
  })

  it('keeps the header actions while a search that found nothing is being cleared', async () => {
    renderPage()
    await screen.findByText('Write-ahead logging')
    api.get.mockResolvedValueOnce(page([], { total: 0 }))
    fireEvent.change(screen.getByRole('combobox', { name: 'Category' }), { target: { value: 'research' } })
    await screen.findByText('No bookmarks match')
    api.get.mockReturnValueOnce(new Promise(() => {}))
    fireEvent.change(screen.getByRole('combobox', { name: 'Category' }), { target: { value: 'all' } })
    await waitFor(() => expect(api.get).toHaveBeenCalledTimes(3))

    expect(screen.queryByText('Nothing saved yet')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'More bookmark actions' })).toBeInTheDocument()
  })

  it('keeps Open one tap away and deletes a bookmark only after confirming', async () => {
    renderPage()
    await screen.findByText('Write-ahead logging')
    expect(screen.getByRole('link', { name: 'Open Write-ahead logging' })).toHaveAttribute('href', 'https://example.com/1')

    fireEvent.click(screen.getByRole('button', { name: 'More for Write-ahead logging' }))
    fireEvent.click(screen.getByRole('menuitem', { name: 'Delete…' }))
    expect(api.delete).not.toHaveBeenCalled()

    const dialog = screen.getByRole('dialog', { name: 'Delete this bookmark?' })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(api.delete).toHaveBeenCalledWith('/api/bookmarks/1'))
  })

  it('cancelling the confirm deletes nothing', async () => {
    renderPage()
    await screen.findByText('Write-ahead logging')
    fireEvent.click(screen.getByRole('button', { name: 'More for Okapi BM25' }))
    fireEvent.click(screen.getByRole('menuitem', { name: 'Delete…' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cancel' }))
    expect(api.delete).not.toHaveBeenCalled()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('deletes all bookmarks after confirming', async () => {
    renderPage()
    await screen.findByText('Write-ahead logging')
    fireEvent.click(screen.getByRole('button', { name: 'More bookmark actions' }))
    fireEvent.click(screen.getByRole('menuitem', { name: 'Delete all bookmarks…' }))
    const dialog = screen.getByRole('dialog', { name: 'Delete all 12 bookmarks?' })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Delete all' }))
    await waitFor(() => expect(api.delete).toHaveBeenCalledWith('/api/bookmarks/all'))
  })

  it('shows an error with a way to retry when the list fails to load', async () => {
    api.get.mockRejectedValueOnce(new Error('offline'))
    renderPage()
    expect(await screen.findByText("Couldn't load your bookmarks")).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('Write-ahead logging')).toBeInTheDocument()
  })

  it('invites a new user to save something', async () => {
    api.get.mockResolvedValue(page([], { total: 0 }))
    renderPage()
    expect(await screen.findByText('Nothing saved yet')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Install the extension' })).toHaveAttribute('href', '/extension/download')
    // The empty state carries the only Add button, and there is nothing to delete yet.
    expect(screen.getAllByRole('button', { name: 'Add bookmark' })).toHaveLength(1)
    expect(screen.queryByRole('button', { name: 'More bookmark actions' })).not.toBeInTheDocument()
  })

  it('keeps the header actions when a filter matches nothing in a library that has bookmarks', async () => {
    renderPage()
    await screen.findByText('Write-ahead logging')
    api.get.mockResolvedValue(page([], { total: 0 }))
    fireEvent.change(screen.getByRole('combobox', { name: 'Category' }), { target: { value: 'research' } })
    expect(await screen.findByText('No bookmarks match')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'More bookmark actions' })).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: 'Add bookmark' }).length).toBeGreaterThan(0)
  })

  it('asks for a note on a Reel that says too little, saves it and stops asking', async () => {
    api.get.mockResolvedValue(page([
      bookmark(5, '@someone: wait for it', { url: 'https://www.instagram.com/reel/DT2e6CADS-D/?igsh=x', needs_note: true }),
    ]))
    api.put.mockResolvedValue({ data: { bookmark: { id: 5, description: 'docker networking' } } })
    renderPage()
    expect(await screen.findByText('Instagram Reel')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /Add why you saved it/ }))
    fireEvent.change(screen.getByLabelText('Note'), { target: { value: ' docker networking' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save note' }))

    expect(await screen.findByTitle('docker networking')).toBeInTheDocument()
    expect(api.put).toHaveBeenCalledWith('/api/bookmarks/5/notes', { notes: ' docker networking' })
    expect(screen.queryByLabelText('Note')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Add why you saved it/ })).not.toBeInTheDocument()
  })

  it('sends the video of a Reel that could not be read', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    vi.spyOn(HTMLInputElement.prototype, 'click').mockImplementation(() => {})
    api.get.mockResolvedValue(page([
      bookmark(5, 'A reel', { url: 'https://www.instagram.com/reel/DT2e6CADS-D/', has_content: false, scrape_status: 'BLOCKED' }),
    ]))
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: /Couldn't read this page/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Add the video' }))
    const file = new File(['x'], 'reel.mp4', { type: 'video/mp4' })
    const cleared = vi.spyOn(screen.getByLabelText("The Reel's video"), 'value', 'set')

    api.put.mockRejectedValueOnce({ response: { status: 415 } })
    fireEvent.change(screen.getByLabelText("The Reel's video"), { target: { files: [file] } })
    expect(await screen.findByRole('alert')).toHaveTextContent("isn't a video")
    expect(cleared).toHaveBeenCalledWith('') // so that the browser reports the same file when it is picked again

    api.put.mockRejectedValueOnce({ response: { status: 429, data: { error: 'ai_quota_used_up', message: 'Your Gemini quota is used up.' } } })
    fireEvent.change(screen.getByLabelText("The Reel's video"), { target: { files: [file] } })
    expect(await screen.findByText('Your Gemini quota is used up.')).toBeInTheDocument()

    api.put.mockResolvedValueOnce({ data: {} })
    fireEvent.change(screen.getByLabelText("The Reel's video"), { target: { files: [file] } })
    expect(await screen.findByText(/Fuze is reading the video/)).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(api.put).toHaveBeenLastCalledWith('/api/bookmarks/5/video', file, expect.objectContaining({ headers: { 'Content-Type': 'video/mp4' } }))
  })

  it('offers to add a video only for Instagram posts', async () => {
    api.get.mockResolvedValue(page([bookmark(6, 'A page', { has_content: false, scrape_status: 'FAILED' })]))
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: /Couldn't read this page/ }))
    expect(screen.queryByRole('button', { name: 'Add the video' })).not.toBeInTheDocument()
  })

  it('keeps the typed note when saving it fails', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    api.get.mockResolvedValue(page([bookmark(5, 'A reel', { needs_note: true })]))
    api.put.mockRejectedValue(new Error('offline'))
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: /Add why you saved it/ }))
    fireEvent.change(screen.getByLabelText('Note'), { target: { value: 'docker' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save note' }))
    expect(await screen.findByRole('alert')).toHaveTextContent("Couldn't save the note")
    expect(screen.getByLabelText('Note')).toHaveValue('docker')
  })

  it('shows the reading status of a page that has not been read yet, and the note for one that could not be', async () => {
    api.get.mockResolvedValue(page([
      bookmark(3, 'Cold starts', { has_content: false, scrape_status: 'PENDING' }),
      bookmark(4, 'Members only', { has_content: false, scrape_status: 'FAILED' }),
    ]))
    renderPage()
    expect(await screen.findByText('Still reading this page')).toBeInTheDocument()

    // A short label on the row; the full guidance opens from it with a click or the keyboard.
    const toggle = screen.getByRole('button', { name: "Couldn't read this page" })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByTestId('unreadable-note')).not.toBeInTheDocument()
    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    const note = screen.getByTestId('unreadable-note')
    expect(note).toHaveTextContent("Fuze couldn't read this page; it may be private, need a login or be gone.")
    expect(toggle).toHaveAttribute('aria-controls', note.id)
    fireEvent.click(toggle)
    expect(screen.queryByTestId('unreadable-note')).not.toBeInTheDocument()
  })

  describe('search by meaning', () => {
    const search = async (query) => {
      renderPage()
      await screen.findByText('Write-ahead logging')
      fireEvent.click(screen.getByRole('radio', { name: 'Meaning' }))
      fireEvent.change(screen.getByRole('searchbox', { name: /describe/i }), { target: { value: query } })
      fireEvent.click(screen.getByRole('button', { name: 'Search' }))
    }

    it('sends the same request as before and shows results in the order returned, without a match percentage', async () => {
      api.post.mockResolvedValue({
        data: {
          results: [
            {
              id: 1,
              title: 'Write-ahead logging',
              url: 'https://sqlite.org/wal.html',
              similarity_percentage: 77.2,
              content_snippet: 'Write-ahead logging Readers keep reading the old pages while a writer appends. A checkpoint later copies the log back into the main database file.',
            },
            { id: 2, title: 'Okapi BM25', url: 'https://en.wikipedia.org/wiki/Okapi_BM25', similarity_percentage: 51, content_snippet: 'A ranking function.' },
          ],
        },
      })
      await search('when does a checkpoint copy the log back')

      await screen.findByText(/2 results for/)
      expect(api.post).toHaveBeenCalledWith('/api/search/supabase-semantic', { query: 'when does a checkpoint copy the log back', limit: 8 })
      const titles = screen.getAllByRole('link').filter((a) => !a.getAttribute('aria-label')).map((a) => a.textContent)
      expect(titles.slice(-2)).toEqual(['Write-ahead logging', 'Okapi BM25'])
      expect(screen.queryByText(/% match|77%|Relevance/)).not.toBeInTheDocument()

      const marks = document.querySelectorAll('mark')
      expect([...marks].map((m) => m.textContent)).toEqual(['A checkpoint later copies the log back into the main database file.'])
    })

    it('does not show the words list count over meaning results', async () => {
      api.post.mockResolvedValue({ data: { results: [{ id: 2, title: 'Okapi BM25', url: 'https://en.wikipedia.org/wiki/Okapi_BM25', content_snippet: 'A ranking function.' }] } })
      await search('ranking functions')
      await screen.findByText(/1 result for/)
      expect(screen.queryByText('12 saved')).not.toBeInTheDocument()
    })

    it('says when nothing was found', async () => {
      api.post.mockResolvedValue({ data: { results: [] } })
      await search('best pizza in naples')
      expect(await screen.findByText('Nothing found')).toBeInTheDocument()
    })

    it('shows the server note when it fell back to a word search', async () => {
      api.post.mockResolvedValue({ data: { results: [], source: 'fallback', message: 'Using fallback search mode' } })
      await search('anything')
      expect(await screen.findByText('Using fallback search mode')).toBeInTheDocument()
    })

    it('shows an error when the search fails', async () => {
      api.post.mockRejectedValue(new Error('down'))
      await search('anything')
      expect(await screen.findByRole('alert')).toHaveTextContent("Search by meaning didn't work. Try again.")
    })
  })

  it('goes back a page when the last bookmark of the last page is deleted', async () => {
    renderPage()
    await screen.findByText('Write-ahead logging')
    api.get.mockImplementation((_, { params }) => Promise.resolve(params.page === 2
      ? page([], { total: 10, pages: 1 })
      : page([bookmark(3, 'Left over')], { total: 10, pages: 1 })))
    fireEvent.click(screen.getByRole('button', { name: /next/i }))
    expect(await screen.findByText('Left over')).toBeInTheDocument()
    expect(screen.queryByText('Nothing saved yet')).not.toBeInTheDocument()
  })

  it('says that a video waits for the transcript, until it is there', async () => {
    api.get.mockResolvedValue(page([bookmark(8, 'Go Class', { waiting_for_browser: true })]))
    renderPage()
    expect(await screen.findByText('Waiting for your Chrome')).toBeInTheDocument()
    api.get.mockResolvedValue(page([bookmark(8, 'Go Class', { waiting_for_browser: false })]))
    window.dispatchEvent(new CustomEvent('fuzeRealtimeEvent', { detail: { type: 'bookmark.pipeline.embedding.completed', bookmark_id: 8 } }))
    await waitFor(() => expect(screen.queryByText('Waiting for your Chrome')).not.toBeInTheDocument(), { timeout: 3000 })
  })

  it('shows the title once a page in the list has been read', async () => {
    api.get.mockResolvedValue(page([bookmark(7, 'Untitled Bookmark', { has_content: false, scrape_status: 'PENDING' })]))
    renderPage()
    expect(await screen.findByText('Still reading this page')).toBeInTheDocument()
    api.get.mockResolvedValue(page([bookmark(7, 'Tuning pgvector')]))
    window.dispatchEvent(new CustomEvent('fuzeRealtimeEvent', { detail: { type: 'bookmark.pipeline.scrape.completed', bookmark_id: 7 } }))
    expect(await screen.findByText('Tuning pgvector', {}, { timeout: 3000 })).toBeInTheDocument()

    const calls = api.get.mock.calls.length
    window.dispatchEvent(new CustomEvent('fuzeRealtimeEvent', { detail: { type: 'bookmark.pipeline.analysis.completed', bookmark_id: 7 } }))
    await new Promise((resolve) => setTimeout(resolve, 1200))
    expect(api.get).toHaveBeenCalledTimes(calls)   // nothing left to fill in
  })
})
