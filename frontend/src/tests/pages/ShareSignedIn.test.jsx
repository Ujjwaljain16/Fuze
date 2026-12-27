/** A share opened while signed in: what is saved is the link and the user's own words, never the page's text. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ isAuthenticated: true, loading: false }) }))
vi.mock('../../services/api', () => ({ default: { get: vi.fn(), post: vi.fn() } }))

import api from '../../services/api'
import ShareHandler from '../../pages/ShareHandler'

const REEL = 'https://www.instagram.com/reel/DT2e6CADS-D/?igsh=x'
const answers = (preview) => api.post.mockImplementation((url) =>
  url.endsWith('/extract-url') ? preview : Promise.resolve({ data: { message: 'Bookmark saved' } }))
const openShare = (shared) =>
  render(<MemoryRouter initialEntries={[`/share?${new URLSearchParams(shared)}`]}><ShareHandler /></MemoryRouter>)
const saved = () => api.post.mock.calls.find(([url]) => url.endsWith('/quick-save'))?.[1]

describe('a share opened while signed in', () => {
  beforeEach(() => vi.clearAllMocks())

  it("saves the typed note, not the page's text", async () => {
    answers(Promise.resolve({ data: { success: true, title: '@devops: Docker networking', description: 'Instagram Reel by @devops' } }))
    openShare({ title: 'Instagram', text: REEL })
    await screen.findByText('@devops: Docker networking')
    fireEvent.change(screen.getByLabelText(/Why are you saving this/), { target: { value: 'for the infra project' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save bookmark' }))
    await waitFor(() => expect(saved()).toEqual({ url: REEL, title: '@devops: Docker networking', description: 'for the infra project' }))
  })

  it('can be saved before the preview arrives, leaving the title to the server', async () => {
    answers(new Promise(() => {}))
    openShare({ title: 'Instagram', text: REEL })
    fireEvent.click(await screen.findByRole('button', { name: 'Save bookmark' }))
    await waitFor(() => expect(saved()).toEqual({ url: REEL, title: '', description: '' }))
  })

  it('starts the note from the words shared with the link', async () => {
    answers(Promise.resolve({ data: { success: false } }))
    openShare({ text: 'Try this at work https://example.com/a' })
    expect(await screen.findByLabelText(/Why are you saving this/)).toHaveValue('Try this at work')
  })
})
