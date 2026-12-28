import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { ChevronLeft, ListPlus, Plus, RotateCw } from 'lucide-react'
import { useAuth } from '../contexts/AuthContext'
import { useToast } from '../contexts/ToastContext'
import api, { getApiErrorCode, getApiErrorMessage } from '../services/api'
import { clearContextCaches } from '../services/contextCache'
import { Button } from '../components/ui/Button'
import { cx, focusRing } from '../components/ui/classes'
import { ConfirmDialog, Dialog } from '../components/ui/Dialog'
import { FormField, SelectField, TextAreaField, TextField } from '../components/ui/Field'
import { EmptyState, Skeleton, SkeletonRows } from '../components/ui/States'
import TaskItem from '../components/projects/TaskItem'

// The server tries a slow model more than once before it gives up.
const SUGGEST_TIMEOUT_MS = 120000
const EMPTY_SUBTASK = { title: '', description: '' }

const ProjectDetail = () => {
  const { id } = useParams()
  const { isAuthenticated } = useAuth()
  const { success, error } = useToast()
  const navigate = useNavigate()

  const [project, setProject] = useState(null)
  const [tasks, setTasks] = useState([])
  const [loading, setLoading] = useState(true)
  const [tasksLoading, setTasksLoading] = useState(false)
  const [tasksError, setTasksError] = useState(false)
  const [showAITaskModal, setShowAITaskModal] = useState(false)
  const [loadError, setLoadError] = useState(false)
  const [aiGenerating, setAiGenerating] = useState(false)
  const [skillLevel, setSkillLevel] = useState('intermediate')
  const [expandedTasks, setExpandedTasks] = useState(new Set())
  const [newSubtask, setNewSubtask] = useState(EMPTY_SUBTASK)
  const [addingSubtaskTo, setAddingSubtaskTo] = useState(null)
  const [showCreateTaskModal, setShowCreateTaskModal] = useState(false)
  const [newTaskTitle, setNewTaskTitle] = useState('')
  const [newTaskDescription, setNewTaskDescription] = useState('')
  const [isCreatingTask, setIsCreatingTask] = useState(false)
  const [isCreatingSubtask, setIsCreatingSubtask] = useState(false)
  const [isUpdatingSubtask, setIsUpdatingSubtask] = useState(false)
  const [pendingDelete, setPendingDelete] = useState(null) // { kind: 'task' | 'subtask', item }
  const [isDeleting, setIsDeleting] = useState(false)

  useEffect(() => {
    if (isAuthenticated && id) {
      fetchProjectData()
      fetchTasks()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isAuthenticated, id])

  const fetchProjectData = async () => {
    try {
      setLoading(true)
      setLoadError(false)
      const projectRes = await api.get(`/api/projects/${id}`)

      // Backend returns project directly in response.data, not in response.data.project
      if (!projectRes.data || !projectRes.data.id) {
        console.error('Project not found in response:', projectRes.data)
        setProject(null)
        error('Project not found')
        return
      }
      setProject(projectRes.data)
    } catch (err) {
      console.error('Error fetching project data:', err)
      setProject(null)
      if (err.response?.status === 404) {
        error('Project not found')
      } else if (err.response?.status === 403) {
        error('You do not have access to this project')
      } else {
        setLoadError(true)
      }
    } finally {
      setLoading(false)
    }
  }

  const fetchTasks = async () => {
    try {
      setTasksLoading(true)
      setTasksError(false)
      const response = await api.get(`/api/tasks/project/${id}`)
      setTasks(response.data.tasks || [])
    } catch (err) {
      console.error('Error fetching tasks:', err)
      setTasksError(true)
    } finally {
      setTasksLoading(false)
    }
  }

  const handleAIGenerateTasks = async () => {
    try {
      setAiGenerating(true)
      const response = await api.post('/api/tasks/ai-breakdown', {
        project_id: parseInt(id),
        project_description: project.description,
        skill_level: skillLevel,
      }, { timeout: SUGGEST_TIMEOUT_MS })

      if (response.data.success) {
        const n = response.data.tasks.length
        success(`Added ${n} suggested ${n === 1 ? 'task' : 'tasks'}`)
        setShowAITaskModal(false)
        clearContextCaches()
        fetchTasks()
      } else {
        error("Couldn't suggest tasks")
      }
    } catch (err) {
      console.error('Error generating AI tasks:', err)
      // Every answer from Fuze has a code. Without one it may still be working, and asking again adds more tasks.
      const code = getApiErrorCode(err)
      if (!code || code === 'ai_breakdown_running') {
        setShowAITaskModal(false)
        clearContextCaches()
        fetchTasks()
      }
      error(code
        ? getApiErrorMessage(err, "Couldn't suggest tasks. Try again.")
        : 'No answer yet. The tasks may still be added, so check the list in a minute before you ask again.')
    } finally {
      setAiGenerating(false)
    }
  }

  const closeCreateTask = () => {
    setShowCreateTaskModal(false)
    setNewTaskTitle('')
    setNewTaskDescription('')
  }

  const handleCreateTask = async (e) => {
    e?.preventDefault()
    if (!newTaskTitle.trim()) {
      error('Task title is required')
      return
    }

    setIsCreatingTask(true)
    try {
      await api.post('/api/tasks', {
        project_id: parseInt(id),
        title: newTaskTitle,
        description: newTaskDescription,
      })
      success('Task added')
      closeCreateTask()
      clearContextCaches()
      await fetchTasks()
    } catch (err) {
      console.error('Error creating task:', err)
      error(getApiErrorMessage(err, "Couldn't add the task. Try again."))
    } finally {
      setIsCreatingTask(false)
    }
  }

  const confirmDelete = async () => {
    const { kind, item } = pendingDelete
    setIsDeleting(true)
    try {
      await api.delete(kind === 'task' ? `/api/tasks/${item.id}` : `/api/tasks/subtasks/${item.id}`)
      success(kind === 'task' ? 'Task deleted' : 'Subtask deleted')
      setPendingDelete(null)
      clearContextCaches()
      await fetchTasks()
    } catch (err) {
      console.error(`Error deleting ${kind}:`, err)
      setPendingDelete(null)
      error(getApiErrorMessage(err, `Couldn't delete the ${kind}. Try again.`))
    } finally {
      setIsDeleting(false)
    }
  }

  const toggleTaskExpanded = (taskId) => {
    const next = new Set(expandedTasks)
    if (next.has(taskId)) next.delete(taskId)
    else next.add(taskId)
    setExpandedTasks(next)
  }

  const toggleAddingSubtask = (taskId) => {
    setAddingSubtaskTo(addingSubtaskTo === taskId ? null : taskId)
    setNewSubtask(EMPTY_SUBTASK)
  }

  const handleCreateSubtask = async (taskId) => {
    if (!newSubtask.title.trim()) {
      error('Subtask title is required')
      return
    }

    setIsCreatingSubtask(true)
    try {
      await api.post(`/api/tasks/${taskId}/subtasks`, {
        title: newSubtask.title,
        description: newSubtask.description,
      })
      success('Subtask added')
      setNewSubtask(EMPTY_SUBTASK)
      setAddingSubtaskTo(null)
      // Show the list the new subtask landed in.
      setExpandedTasks((prev) => new Set(prev).add(taskId))
      clearContextCaches()
      await fetchTasks()
    } catch (err) {
      console.error('Error creating subtask:', err)
      error(getApiErrorMessage(err, "Couldn't add the subtask. Try again."))
    } finally {
      setIsCreatingSubtask(false)
    }
  }

  const handleUpdateSubtask = async (subtask, completed) => {
    setIsUpdatingSubtask(true)
    try {
      await api.put(`/api/tasks/subtasks/${subtask.id}`, { completed })
      clearContextCaches()
      await fetchTasks()
      success(completed ? 'Subtask marked as done' : 'Subtask marked as not done')
    } catch (err) {
      console.error('Error updating subtask:', err)
      error(getApiErrorMessage(err, "Couldn't update the subtask. Try again."))
    } finally {
      setIsUpdatingSubtask(false)
    }
  }

  if (!isAuthenticated) {
    return (
      <div className="page min-h-screen px-4 py-10 md:px-10">
        <EmptyState title="Log in to see this project" actions={<Button variant="primary" onClick={() => navigate('/login')}>Log in</Button>} />
      </div>
    )
  }

  const backLink = (
    <Link to="/projects" className={cx('inline-flex items-center gap-1 rounded-sm text-small text-muted hover:text-ink', focusRing)}>
      <ChevronLeft aria-hidden="true" className="size-4" />
      Projects
    </Link>
  )

  if (loading) {
    return (
      <div className="page min-h-screen px-4 pb-16 pt-5 md:px-10 md:pt-8">
        <div className="mx-auto max-w-[880px]" role="status" aria-label="Loading the project">
          {backLink}
          <Skeleton className="mt-4 h-7 w-1/2" />
          <Skeleton className="mt-3 h-4 w-3/4" />
          <div className="mt-8"><SkeletonRows count={4} label="Loading tasks" /></div>
        </div>
      </div>
    )
  }

  if (loadError) {
    return (
      <div className="page min-h-screen px-4 pb-16 pt-5 md:px-10 md:pt-8">
        {backLink}
        <EmptyState
          title="Couldn't load this project"
          actions={<Button onClick={() => { fetchProjectData(); fetchTasks() }}>Try again</Button>}
        >
          Fuze couldn&apos;t reach the server. Check your connection, then try again.
        </EmptyState>
      </div>
    )
  }

  if (!project) {
    return (
      <div className="page min-h-screen px-4 pb-16 pt-5 md:px-10 md:pt-8">
        {backLink}
        <EmptyState
          title="Project not found"
          actions={<Button onClick={() => navigate('/projects')}>Back to projects</Button>}
        >
          This project doesn&apos;t exist, or it belongs to another account.
        </EmptyState>
      </div>
    )
  }

  const technologies = project.technologies
    ? project.technologies.split(',').map((t) => t.trim()).filter(Boolean).join(', ')
    : ''

  const taskActions = (
    <>
      <Button icon={ListPlus} onClick={() => setShowAITaskModal(true)}>Suggest tasks</Button>
      <Button variant="primary" icon={Plus} onClick={() => setShowCreateTaskModal(true)}>Add task</Button>
    </>
  )

  return (
    <div className="page min-h-screen px-4 pb-16 pt-5 md:px-10 md:pt-8">
      <div className="mx-auto max-w-[880px]">
        {backLink}
        <header className="mt-3">
          <h1 className="text-heading font-semibold tracking-[-0.01em] text-ink">{project.title}</h1>
          {project.description && <p className="mt-2 max-w-[72ch] text-body text-muted">{project.description}</p>}
          {technologies && <p className="mt-2 text-small text-faint">{technologies}</p>}
        </header>

        <section className="mt-8" aria-labelledby="tasks-heading" aria-busy={tasksLoading}>
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-rule pb-3">
            <h2 id="tasks-heading" className="text-title font-semibold text-ink">
              Tasks {tasks.length > 0 && <span className="font-normal text-muted tabular-nums">({tasks.length})</span>}
            </h2>
            {tasks.length > 0 && <div className="flex flex-wrap gap-2">{taskActions}</div>}
          </div>

          {tasksLoading && tasks.length === 0 ? (
            <SkeletonRows count={3} label="Loading tasks" />
          ) : tasksError && tasks.length === 0 ? (
            <EmptyState title="Couldn't load the tasks" actions={<Button icon={RotateCw} onClick={fetchTasks}>Try again</Button>}>
              Fuze couldn&apos;t reach the server. Check your connection, then try again.
            </EmptyState>
          ) : tasks.length > 0 ? (
            <ul>
              {tasks.map((task) => (
                <TaskItem
                  key={task.id}
                  task={task}
                  expanded={expandedTasks.has(task.id)}
                  onToggle={() => toggleTaskExpanded(task.id)}
                  adding={addingSubtaskTo === task.id}
                  onToggleAdding={() => toggleAddingSubtask(task.id)}
                  newSubtask={newSubtask}
                  onNewSubtaskChange={setNewSubtask}
                  onCreateSubtask={() => handleCreateSubtask(task.id)}
                  creatingSubtask={isCreatingSubtask}
                  onToggleSubtask={handleUpdateSubtask}
                  updatingSubtask={isUpdatingSubtask}
                  onDeleteTask={(item) => setPendingDelete({ kind: 'task', item })}
                  onDeleteSubtask={(item) => setPendingDelete({ kind: 'subtask', item })}
                  deleting={isDeleting}
                />
              ))}
            </ul>
          ) : (
            <EmptyState title="No tasks yet" actions={taskActions}>
              Add the steps of this project yourself, or let Fuze suggest a breakdown from the description. Tasks also
              sharpen the recommendations for this project.
            </EmptyState>
          )}
        </section>
      </div>

      <Dialog
        open={showCreateTaskModal}
        onClose={isCreatingTask ? () => {} : closeCreateTask}
        size="md"
        labelledBy="new-task-title"
        title="Add a task"
        actions={(
          <>
            <Button onClick={closeCreateTask} disabled={isCreatingTask}>Cancel</Button>
            <Button type="submit" form="new-task-form" variant="primary" icon={Plus} disabled={!newTaskTitle.trim() || isCreatingTask}>
              {isCreatingTask ? 'Adding…' : 'Add task'}
            </Button>
          </>
        )}
      >
        <form id="new-task-form" onSubmit={handleCreateTask} className="mt-2 space-y-4">
          <FormField label="Title" htmlFor="new-task-title-input">
            <TextField id="new-task-title-input" value={newTaskTitle} onChange={(e) => setNewTaskTitle(e.target.value)} placeholder="Set up the development environment" autoFocus />
          </FormField>
          <FormField label="Description" htmlFor="new-task-description" optional>
            <TextAreaField id="new-task-description" rows={4} value={newTaskDescription} onChange={(e) => setNewTaskDescription(e.target.value)} placeholder="What needs to be done" />
          </FormField>
        </form>
      </Dialog>

      <Dialog
        open={showAITaskModal}
        onClose={aiGenerating ? () => {} : () => setShowAITaskModal(false)}
        labelledBy="suggest-tasks-title"
        title="Suggest tasks"
        actions={(
          <>
            <Button onClick={() => setShowAITaskModal(false)} disabled={aiGenerating}>Cancel</Button>
            <Button variant="primary" onClick={handleAIGenerateTasks} disabled={aiGenerating}>
              {aiGenerating ? 'Suggesting…' : 'Suggest tasks'}
            </Button>
          </>
        )}
      >
        <p>
          Gemini reads the project description and adds 5 to 8 tasks, with time estimates, technologies and what
          done looks like, pitched at your level.
        </p>
        <FormField label="Your experience with this" htmlFor="skill-level" className="mt-4">
          <SelectField id="skill-level" value={skillLevel} onChange={(e) => setSkillLevel(e.target.value)}>
            <option value="beginner">Beginner: new to this</option>
            <option value="intermediate">Intermediate: some experience</option>
            <option value="advanced">Advanced: experienced</option>
          </SelectField>
        </FormField>
      </Dialog>

      <ConfirmDialog
        open={pendingDelete !== null}
        busy={isDeleting}
        title={pendingDelete?.kind === 'subtask' ? 'Delete this subtask?' : 'Delete this task?'}
        confirmLabel="Delete"
        onConfirm={confirmDelete}
        onCancel={() => setPendingDelete(null)}
      >
        <span className="font-medium text-ink">{pendingDelete?.item.title}</span>
        {pendingDelete?.kind === 'task' ? ' and its subtasks will be removed.' : ' will be removed.'} This can’t be undone.
      </ConfirmDialog>
    </div>
  )
}

export default ProjectDetail
