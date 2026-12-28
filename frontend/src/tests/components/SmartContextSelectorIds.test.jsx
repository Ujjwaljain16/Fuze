/**
 * Task and subtask contexts must carry the ids Recommendations and feedbackContext read (project_id,
 * task_id). The picker sent camelCase projectId/taskId, so recommendation requests and ratings for a task
 * or subtask went out without their project and task.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'

vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal()
  const project = {
    id: 12, title: 'Notes app', description: 'find a note by meaning', technologies: 'pgvector',
    tasks: [{ id: 5, title: 'Rate limit login', description: '', subtasks: [{ id: 9, title: 'Pick a limit', description: '' }] }],
  }
  return {
    ...actual,
    default: {
      get: vi.fn((url) => {
        if (url.startsWith('/api/projects')) return Promise.resolve({ data: { projects: [project] } })
        if (url.includes('recent-contexts')) return Promise.resolve({ data: { success: true, recent: [] } })
        return Promise.resolve({ data: { success: true, contexts: [] } })
      }),
      post: vi.fn(),
      defaults: { headers: { common: {} } },
      interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } },
    },
  }
})

import api from '../../services/api'
import SmartContextSelector from '../../components/SmartContextSelector'
import { feedbackContext } from '../../utils/feedbackContext'

const open = async () => {
  const onSelect = vi.fn()
  render(<SmartContextSelector onSelect={onSelect} onClose={vi.fn()} />)
  fireEvent.click(await screen.findByRole('button', { name: 'Show tasks for Notes app' }))
  return onSelect
}

describe('SmartContextSelector context ids', () => {
  beforeEach(() => localStorage.clear())

  it('gives a task context its project_id', async () => {
    const onSelect = await open()
    fireEvent.click(await screen.findByText('Rate limit login'))

    const context = onSelect.mock.calls[0][0]
    expect(context).toMatchObject({ type: 'task', id: 5, project_id: 12 })
    expect(feedbackContext(context, [], 1)).toMatchObject({ project_id: 12, task_id: 5 })
  })

  it('gives a subtask context its project_id and task_id', async () => {
    const onSelect = await open()
    fireEvent.click(await screen.findByRole('button', { name: 'Show subtasks for Rate limit login' }))
    fireEvent.click(await screen.findByText('Pick a limit'))

    const context = onSelect.mock.calls[0][0]
    expect(context).toMatchObject({ type: 'subtask', id: 9, project_id: 12, task_id: 5 })
    expect(feedbackContext(context, [], 1)).toMatchObject({ project_id: 12, task_id: 5 })
  })

  it('offers the projects beyond the first page too', async () => {
    const answers = api.get.getMockImplementation()
    api.get.mockImplementation((url, { params } = {}) => (url.startsWith('/api/projects')
      ? Promise.resolve({ data: { projects: [{ id: params?.page || 1, title: `From page ${params?.page || 1}`, tasks: [] }], pages: 2 } })
      : answers(url)))
    render(<SmartContextSelector onSelect={vi.fn()} onClose={vi.fn()} />)
    expect(await screen.findByText('From page 1')).toBeInTheDocument()
    expect(screen.getByText('From page 2')).toBeInTheDocument()
    api.get.mockImplementation(answers)
  })

  it('says so when projects fail to load, and shows them although recent items failed', async () => {
    localStorage.clear()
    sessionStorage.clear()
    const answers = api.get.getMockImplementation()
    api.get.mockImplementation(() => Promise.reject(new Error('500')))
    render(<SmartContextSelector onSelect={vi.fn()} onClose={vi.fn()} />)
    expect(await screen.findByText(/Couldn't load your projects/)).toBeInTheDocument()
    expect(screen.queryByText(/No projects yet/)).not.toBeInTheDocument()

    api.get.mockImplementation((url) => (url.includes('recent-contexts') ? Promise.reject(new Error('500')) : answers(url)))
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('Notes app')).toBeInTheDocument()
    api.get.mockImplementation(answers)
  })
})
