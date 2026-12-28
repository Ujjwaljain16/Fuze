/** A share opened while signed in: what is saved is the link and the user's own words, never the page's text. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ isAuthenticated: true, loading: false }) }))
vi.mock('../../services/api', () => ({ default: { get: vi.fn(), post: vi.fn(), put: vi.fn() } }))

import api from '../../services/api'
import ShareHandler from '../../pages/ShareHandler'

const PAGE = 'https://example.com/docker'
const REEL = 'https://www.instagram.com/reel/DT2e6CADS-D/?igsh=x'
const answers = (preview) => api.post.mockImplementation((url) =>
  url.endsWith('/extract-url') ? preview : Promise.resolve({ data: { message: 'Bookmark saved', bookmark: { id: 9 } } }))
const openShare = (shared) =>
  render(<MemoryRouter initialEntries={[`/share?${new URLSearchParams(shared)}`]}><ShareHandler /></MemoryRouter>)
const saved = () => api.post.mock.calls.find(([url]) => url.endsWith('/quick-save'))?.[1]

describe('a share opened while signed in', () => {
  beforeEach(() => vi.clearAllMocks())

  it("saves the typed note, not the page's text", async () => {
    answers(Promise.resolve({ data: { success: true, title: 'Docker networking', description: 'Bridge, host and overlay' } }))
    openShare({ title: 'Untitled', text: PAGE })
    await screen.findByText('Docker networking')
    fireEvent.change(screen.getByLabelText(/Why are you saving this/), { target: { value: 'for the infra project' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save bookmark' }))
    await waitFor(() => expect(saved()).toEqual({ url: PAGE, title: 'Docker networking', description: 'for the infra project' }))
  })

  it('can be saved before the preview arrives, leaving the title to the server', async () => {
    answers(new Promise(() => {}))
    openShare({ title: 'Untitled', text: PAGE })
    fireEvent.click(await screen.findByRole('button', { name: 'Save bookmark' }))
    await waitFor(() => expect(saved()).toEqual({ url: PAGE, title: '', description: '' }))
  })

  it('names a video it could not preview by its site, and leaves the title to the server', async () => {
    const short = 'https://youtube.com/shorts/dQw4w9WgXcQ?si=abc'
    answers(Promise.resolve({ data: { success: true, title: 'Untitled', description: '' } }))
    openShare({ text: short })
    expect(await screen.findByRole('heading', { name: 'YouTube Short' })).toBeInTheDocument()
    expect(screen.getAllByText(short)).toHaveLength(1)
    fireEvent.click(screen.getByRole('button', { name: 'Save bookmark' }))
    await waitFor(() => expect(saved()).toEqual({ url: short, title: '', description: '' }))
  })

  it('starts the note from the words shared with the link', async () => {
    answers(Promise.resolve({ data: { success: false } }))
    openShare({ text: 'Try this at work https://example.com/a' })
    expect(await screen.findByLabelText(/Why are you saving this/)).toHaveValue('Try this at work')
  })

  describe('of a Reel', () => {
    const file = new File(['x'], 'reel.mp4', { type: 'video/mp4' })
    const pickVideo = async () => fireEvent.change(await screen.findByLabelText(/^Video/), { target: { files: [file] } })
    const save = () => fireEvent.click(screen.getByRole('button', { name: 'Save bookmark' }))

    it('does not wait for Instagram, and leaves the title to the server', async () => {
      answers(new Promise(() => {}))
      openShare({ title: 'Instagram', text: REEL })
      expect(await screen.findByRole('heading', { name: 'Instagram Reel' })).toBeInTheDocument()
      expect(screen.queryByText('Untitled')).toBeNull()
      save()
      await waitFor(() => expect(saved()).toEqual({ url: REEL, title: '', description: '' }))
      expect(api.post.mock.calls.some(([url]) => url.endsWith('/extract-url'))).toBe(false)
      expect(api.put).not.toHaveBeenCalled()
    })

    it('knows the link the Instagram app shares, which does not name the post', async () => {
      const link = 'https://www.instagram.com/share/I8z3lD3S4'
      answers()
      openShare({ text: link })
      expect(await screen.findByRole('heading', { name: 'Instagram post' })).toBeInTheDocument()
      expect(screen.getByLabelText(/^Video/)).toBeInTheDocument()
      save()
      await waitFor(() => expect(saved()).toEqual({ url: link, title: '', description: '' }))
      expect(api.post.mock.calls.some(([url]) => url.endsWith('/extract-url'))).toBe(false)
    })

    it('sends the video that was picked, once the link is saved', async () => {
      answers()
      api.put.mockResolvedValue({})
      openShare({ text: REEL })
      await pickVideo()
      save()
      expect(await screen.findByText(/^Saved\./)).toBeInTheDocument()
      expect(api.put).toHaveBeenCalledWith('/api/bookmarks/9/video', file, expect.anything())
    })

    it('says that the link is saved when the video could not be sent, and can try again', async () => {
      answers()
      api.put.mockRejectedValueOnce({ response: { status: 503 } }).mockResolvedValue({})
      openShare({ text: REEL })
      await pickVideo()
      save()
      expect(await screen.findByRole('alert')).toHaveTextContent("The link is saved, but not the video. Couldn't send the video.")
      save()
      expect(await screen.findByText(/^Saved\./)).toBeInTheDocument()
    })
  })

  it('offers no video for an ordinary page', async () => {
    answers(Promise.resolve({ data: { success: false } }))
    openShare({ text: PAGE })
    await screen.findByLabelText(/Why are you saving this/)
    expect(screen.queryByLabelText(/^Video/)).toBeNull()
  })
})
