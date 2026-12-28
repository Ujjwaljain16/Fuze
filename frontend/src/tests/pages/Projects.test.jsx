import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor, within, fireEvent } from '@testing-library/react'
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
      put: vi.fn(() => Promise.resolve({ data: {} })),
      delete: vi.fn(() => Promise.resolve({ data: {} })),
      defaults: { headers: { common: {} } },
      interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } },
    },
  }
})

import api from '../../services/api'
import Projects from '../../pages/Projects'

const PROJECT = {
  id: 7,
  title: 'Offline notes app',
  description: 'A notes app that works offline.',
  technologies: 'React, IndexedDB',
  created_at: '2026-12-22T10:00:00Z',
}

const renderPage = () =>
  render(
    <BrowserRouter>
      <ToastProvider>
        <Projects />
      </ToastProvider>
    </BrowserRouter>,
  )

describe('Projects page', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    api.get.mockResolvedValue({ data: { projects: [PROJECT] } })
    api.post.mockImplementation((url) => Promise.resolve({ data: url === '/api/projects' ? { project_id: 42 } : {} }))
  })

  it('lists projects with a link to each one', async () => {
    renderPage()
    const link = await screen.findByRole('link', { name: 'Offline notes app' })
    expect(link).toHaveAttribute('href', '/projects/7')
    expect(screen.getByText('React, IndexedDB')).toBeInTheDocument()
  })

  it('lists every project when they span several pages', async () => {
    const all = Array.from({ length: 103 }, (_, i) => ({ ...PROJECT, id: i + 1, title: `Project number ${i + 1}` }))
    // As the server pages: 10 at a time unless asked for more, and never more than 100.
    api.get.mockImplementation((url, { params: { page = 1, per_page: asked = 10 } = {} } = {}) => {
      const size = Math.min(asked, 100)
      return Promise.resolve({ data: { projects: all.slice((page - 1) * size, page * size), pages: Math.ceil(all.length / size) } })
    })
    renderPage()
    expect(await screen.findByText('Project number 1')).toBeInTheDocument()
    expect(screen.getByText('Project number 11')).toBeInTheDocument()
    expect(screen.getByText('Project number 103')).toBeInTheDocument()
  })

  it('creates a project with its tasks and clears the recommendation caches', async () => {
    renderPage()
    await screen.findByText('Offline notes app')
    fireEvent.click(screen.getAllByRole('button', { name: 'New project' })[0])
    const dialog = screen.getByRole('dialog', { name: 'New project' })
    fireEvent.change(within(dialog).getByLabelText('Title'), { target: { value: 'Docs search' } })
    fireEvent.change(within(dialog).getByLabelText('Description'), { target: { value: 'Search the team docs' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Add tasks' }))
    fireEvent.change(within(dialog).getByLabelText('Task title'), { target: { value: 'Pick an index' } })
    fireEvent.change(within(dialog).getByLabelText('Task description'), { target: { value: 'HNSW or IVFFlat' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Add task' }))
    fireEvent.click(within(dialog).getByRole('button', { name: 'Create project' }))

    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/api/tasks', {
      project_id: 42, title: 'Pick an index', description: 'HNSW or IVFFlat',
    }))
    expect(api.post).toHaveBeenCalledWith('/api/projects', { title: 'Docs search', description: 'Search the team docs', technologies: '' })
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/api/recommendations/cache/clear-context'))
    expect(await screen.findByText('Project created, with 1 task')).toBeInTheDocument()
  })

  it('says which part failed when the project was created without all of its tasks', async () => {
    api.post.mockImplementation((url, body) => {
      if (url === '/api/tasks' && body.title === 'Second') return Promise.reject(new Error('offline'))
      return Promise.resolve({ data: url === '/api/projects' ? { project_id: 42 } : {} })
    })
    renderPage()
    await screen.findByText('Offline notes app')
    fireEvent.click(screen.getAllByRole('button', { name: 'New project' })[0])
    const dialog = screen.getByRole('dialog', { name: 'New project' })
    fireEvent.change(within(dialog).getByLabelText('Title'), { target: { value: 'Docs search' } })
    fireEvent.change(within(dialog).getByLabelText('Description'), { target: { value: 'Search the team docs' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Add tasks' }))
    for (const title of ['First', 'Second']) {
      fireEvent.change(within(dialog).getByLabelText('Task title'), { target: { value: title } })
      fireEvent.click(within(dialog).getByRole('button', { name: 'Add task' }))
    }
    fireEvent.click(within(dialog).getByRole('button', { name: 'Create project' }))

    expect(await screen.findByText("Project created, but 1 task couldn't be added: Second. Open the project to add it again.")).toBeInTheDocument()
    expect(screen.queryByText(/with 1 task/)).not.toBeInTheDocument()
  })

  it('edits a project from its menu', async () => {
    renderPage()
    await screen.findByText('Offline notes app')
    fireEvent.click(screen.getByRole('button', { name: 'More for Offline notes app' }))
    fireEvent.click(screen.getByRole('menuitem', { name: 'Edit…' }))
    const dialog = screen.getByRole('dialog', { name: 'Edit project' })
    expect(within(dialog).getByLabelText('Title')).toHaveValue('Offline notes app')
    fireEvent.change(within(dialog).getByLabelText('Title'), { target: { value: 'Offline notes' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(api.put).toHaveBeenCalledWith('/api/projects/7', {
      title: 'Offline notes', description: 'A notes app that works offline.', technologies: 'React, IndexedDB',
    }))
  })

  it('deletes a project only after confirming', async () => {
    renderPage()
    await screen.findByText('Offline notes app')
    fireEvent.click(screen.getByRole('button', { name: 'More for Offline notes app' }))
    fireEvent.click(screen.getByRole('menuitem', { name: 'Delete…' }))
    expect(api.delete).not.toHaveBeenCalled()
    fireEvent.click(within(screen.getByRole('dialog', { name: 'Delete this project?' })).getByRole('button', { name: 'Delete project' }))
    await waitFor(() => expect(api.delete).toHaveBeenCalledWith('/api/projects/7'))
  })

  it('invites a new user to create a project', async () => {
    api.get.mockResolvedValue({ data: { projects: [] } })
    renderPage()
    expect(await screen.findByText('No projects yet')).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: /project/i })).toHaveLength(1)
  })

  it('offers a retry when the list fails to load', async () => {
    api.get.mockRejectedValueOnce(new Error('offline'))
    renderPage()
    expect(await screen.findByText("Couldn't load your projects")).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('Offline notes app')).toBeInTheDocument()
  })
})
