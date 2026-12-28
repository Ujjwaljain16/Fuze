import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor, within, fireEvent } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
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
      post: vi.fn(() => Promise.resolve({ data: {} })),
      put: vi.fn(() => Promise.resolve({ data: {} })),
      delete: vi.fn(() => Promise.resolve({ data: {} })),
      defaults: { headers: { common: {} } },
      interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } },
    },
  }
})

import api from '../../services/api'
import ProjectDetail from '../../pages/ProjectDetail'

const PROJECT = { id: 7, title: 'Offline notes app', description: 'Works offline.', technologies: 'React, IndexedDB' }
const TASKS = [
  {
    id: 1,
    title: 'Cache the app shell',
    description: JSON.stringify({ description: 'Precache the shell.', estimated_time: '2 hours', difficulty: 'beginner', success_criteria: 'Loads offline' }),
    subtasks: [{ id: 11, title: 'Write the service worker', completed: false }],
  },
  { id: 2, title: 'Pick a sync strategy', description: 'Plain text description', subtasks: [] },
]

const renderPage = () =>
  render(
    <MemoryRouter initialEntries={['/projects/7']}>
      <ToastProvider>
        <Routes>
          <Route path="/projects/:id" element={<ProjectDetail />} />
        </Routes>
      </ToastProvider>
    </MemoryRouter>,
  )

describe('ProjectDetail page', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    api.get.mockImplementation((url) => Promise.resolve({ data: url === '/api/projects/7' ? PROJECT : { tasks: TASKS } }))
  })

  it('shows the project and its tasks, with details from suggested tasks', async () => {
    renderPage()
    expect(await screen.findByRole('heading', { name: 'Offline notes app' })).toBeInTheDocument()
    expect(await screen.findByText('Cache the app shell')).toBeInTheDocument()
    expect(screen.getByText('Precache the shell.')).toBeInTheDocument()
    expect(screen.getByText('2 hours, beginner')).toBeInTheDocument()
    expect(screen.getByText('Plain text description')).toBeInTheDocument()
  })

  it('ticks a subtask', async () => {
    renderPage()
    await screen.findByText('Cache the app shell')
    fireEvent.click(screen.getAllByRole('button', { name: /subtasks/i })[0])
    fireEvent.click(screen.getByLabelText('Write the service worker'))
    await waitFor(() => expect(api.put).toHaveBeenCalledWith('/api/tasks/subtasks/11', { completed: true }))
  })

  it('adds a subtask to a task', async () => {
    renderPage()
    await screen.findByText('Cache the app shell')
    fireEvent.click(screen.getAllByRole('button', { name: 'Add subtask' })[0])
    fireEvent.change(screen.getByLabelText('Subtask title'), { target: { value: 'Register it' } })
    fireEvent.submit(screen.getByLabelText('Subtask title').closest('form'))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/api/tasks/1/subtasks', { title: 'Register it', description: '' }))
  })

  it('deletes a task only after confirming', async () => {
    renderPage()
    await screen.findByText('Cache the app shell')
    fireEvent.click(screen.getByRole('button', { name: 'Delete Cache the app shell' }))
    expect(api.delete).not.toHaveBeenCalled()
    fireEvent.click(within(screen.getByRole('dialog', { name: 'Delete this task?' })).getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(api.delete).toHaveBeenCalledWith('/api/tasks/1'))
    expect(api.post).toHaveBeenCalledWith('/api/recommendations/cache/clear-context')
  })

  it('asks for suggested tasks at the chosen level', async () => {
    api.post.mockResolvedValueOnce({ data: { success: true, tasks: [{}, {}, {}] } })
    renderPage()
    await screen.findByText('Cache the app shell')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest tasks' }))
    const dialog = screen.getByRole('dialog', { name: 'Suggest tasks' })
    fireEvent.change(within(dialog).getByLabelText('Your experience with this'), { target: { value: 'advanced' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Suggest tasks' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/api/tasks/ai-breakdown', {
      project_id: 7, project_description: 'Works offline.', skill_level: 'advanced',
    }, { timeout: 120000 }))
    expect(await screen.findByText('Added 3 suggested tasks')).toBeInTheDocument()
  })

  describe('when suggesting tasks fails', () => {
    const suggest = async (failure) => {
      renderPage()
      await screen.findByText('Cache the app shell')
      api.post.mockRejectedValueOnce(failure)
      api.get.mockResolvedValue({ data: { tasks: [...TASKS, { id: 3, title: 'Added by the slow answer', subtasks: [] }] } })
      fireEvent.click(screen.getByRole('button', { name: 'Suggest tasks' }))
      fireEvent.click(within(screen.getByRole('dialog', { name: 'Suggest tasks' })).getByRole('button', { name: 'Suggest tasks' }))
    }

    it('shows the tasks that were added after all when the answer took too long', async () => {
      await suggest(Object.assign(new Error('timeout of 120000ms exceeded'), { code: 'ECONNABORTED', request: {} }))
      expect(await screen.findByText('Added by the slow answer')).toBeInTheDocument()
      expect(screen.getByText(/The tasks may still be added/)).toBeInTheDocument()
      expect(screen.queryByRole('dialog', { name: 'Suggest tasks' })).not.toBeInTheDocument()
    })

    it('says that Fuze is already working on it', async () => {
      await suggest({ response: { status: 409, data: { error: 'ai_breakdown_running', message: 'Already suggesting tasks' } } })
      expect(await screen.findByText('Already suggesting tasks')).toBeInTheDocument()
      expect(await screen.findByText('Added by the slow answer')).toBeInTheDocument()
    })

    it('keeps the dialog open to try again when Fuze says it failed', async () => {
      await suggest({ response: { status: 503, data: { error: 'ai_unavailable', message: "The AI couldn't answer" } } })
      expect(await screen.findByText("The AI couldn't answer")).toBeInTheDocument()
      expect(screen.getByRole('dialog', { name: 'Suggest tasks' })).toBeInTheDocument()
    })
  })

  it('says so when the tasks fail to load, and can try again', async () => {
    const answers = api.get.getMockImplementation()
    api.get.mockImplementation((url) => (url === '/api/projects/7' ? answers(url) : Promise.reject(new Error('offline'))))
    renderPage()
    expect(await screen.findByText("Couldn't load the tasks")).toBeInTheDocument()
    expect(screen.queryByText('No tasks yet')).not.toBeInTheDocument()
    api.get.mockImplementation(answers)
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('Cache the app shell')).toBeInTheDocument()
  })

  it('says so when the project does not exist', async () => {
    api.get.mockRejectedValue({ response: { status: 404 } })
    renderPage()
    expect(await screen.findByRole('heading', { name: 'Project not found' })).toBeInTheDocument()
  })
})
