/**
 * Older and imported rows can have a NULL task or subtask description (the API saves ''), or a JSON
 * description whose fields have the wrong type. The project page must render all of them: a string where
 * a list was expected, or an object where text was expected, used to crash it.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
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
import TaskItem from '../../components/projects/TaskItem'

const PROJECT = { id: 7, title: 'Imported project', description: null, technologies: null }
const TASKS = [
  { id: 1, title: 'Task with no description', description: null,
    subtasks: [{ id: 11, title: 'Subtask with no description', description: null, completed: false }] },
  { id: 2, title: 'Task with an undefined description', subtasks: null },
]

describe('ProjectDetail with NULL descriptions', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    api.get.mockImplementation((url) => Promise.resolve({ data: url === '/api/projects/7' ? PROJECT : { tasks: TASKS } }))
  })

  it('renders tasks and subtasks whose description is null or missing', async () => {
    render(
      <MemoryRouter initialEntries={['/projects/7']}>
        <ToastProvider>
          <Routes><Route path="/projects/:id" element={<ProjectDetail />} /></Routes>
        </ToastProvider>
      </MemoryRouter>,
    )
    expect(await screen.findByRole('heading', { name: 'Imported project' })).toBeInTheDocument()
    expect(await screen.findByText('Task with no description')).toBeInTheDocument()
    expect(screen.getByText('Task with an undefined description')).toBeInTheDocument()
    fireEvent.click(screen.getAllByRole('button', { name: /subtasks/i })[0])
    expect(await screen.findByText('Subtask with no description')).toBeInTheDocument()
  })
})

const ITEM_PROPS = {
  expanded: true, onToggle: vi.fn(), adding: false, onToggleAdding: vi.fn(), newSubtask: { title: '', description: '' },
  onNewSubtaskChange: vi.fn(), onCreateSubtask: vi.fn(), creatingSubtask: false, onToggleSubtask: vi.fn(),
  updatingSubtask: false, onDeleteTask: vi.fn(), onDeleteSubtask: vi.fn(), deleting: false,
}

describe('TaskItem with stored details of the wrong shape', () => {
  it.each([
    ['technologies stored as a string', { key_technologies: 'Flask, Redis' }, 'Flask, Redis'],
    ['prerequisites stored as a string', { prerequisites: 'Python basics' }, 'Python basics'],
    ['a description that is an object', { description: { text: 'x' }, success_criteria: 'Ships' }, 'Ships'],
  ])('renders %s', (_name, details, shown) => {
    render(<ul><TaskItem task={{ id: 1, title: 'Imported task', description: JSON.stringify(details), subtasks: [] }} {...ITEM_PROPS} /></ul>)
    expect(screen.getByText('Imported task')).toBeInTheDocument()
    expect(screen.getByText(shown, { exact: false })).toBeInTheDocument()
  })
})
