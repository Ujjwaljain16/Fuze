import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { Pencil, Plus, RotateCw, Trash2 } from 'lucide-react'
import { useAuth } from '../contexts/AuthContext'
import { useToast } from '../contexts/ToastContext'
import api, { getApiErrorMessage } from '../services/api'
import { clearContextCaches } from '../services/contextCache'
import { fetchAllProjects } from '../services/projects'
import { Button, IconButton } from '../components/ui/Button'
import { cx, focusRing } from '../components/ui/classes'
import { ConfirmDialog } from '../components/ui/Dialog'
import { List, ListRow } from '../components/ui/List'
import { Menu } from '../components/ui/Menu'
import { EmptyState, SkeletonRows } from '../components/ui/States'
import ProjectFormDialog from '../components/projects/ProjectFormDialog'
import { formatSaved } from '../components/bookmarks/format'

const EMPTY_FORM = { title: '', description: '', technologies: '' }
const EMPTY_TASK = { title: '', description: '' }

const taskCountText = (n) => `${n} ${n === 1 ? 'task' : 'tasks'}`

const Projects = () => {
  const { isAuthenticated } = useAuth()
  const { success, error } = useToast()
  const navigate = useNavigate()

  const [projects, setProjects] = useState([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState(false)

  const [formMode, setFormMode] = useState(null) // 'create' | 'edit' | null
  const [editingProject, setEditingProject] = useState(null)
  const [deletingProject, setDeletingProject] = useState(null)
  const [formData, setFormData] = useState(EMPTY_FORM)
  const [tasks, setTasks] = useState([])
  const [newTask, setNewTask] = useState(EMPTY_TASK)
  const [showTasksSection, setShowTasksSection] = useState(false)
  const [saving, setSaving] = useState(false)
  const [isDeleting, setIsDeleting] = useState(false)

  useEffect(() => {
    if (isAuthenticated) {
      fetchProjects()
    }
  }, [isAuthenticated])

  const fetchProjects = async () => {
    try {
      setLoading(true)
      setLoadError(false)
      setProjects(await fetchAllProjects({ includeTasks: false }))
    } catch (err) {
      console.error('Error fetching projects:', err)
      setLoadError(true)
    } finally {
      setLoading(false)
    }
  }

  /** Adds the typed tasks and returns the titles of those that couldn't be added. */
  const createTasks = async (projectId) => {
    const lost = []
    if (tasks.length > 0 && projectId) {
      for (const task of tasks) {
        try {
          await api.post('/api/tasks', {
            project_id: projectId,
            title: task.title,
            description: task.description || '',
          })
        } catch (taskError) {
          console.error('Error creating task:', taskError)
          lost.push(task.title)
        }
      }
    }
    return lost
  }

  const closeForms = () => {
    setFormMode(null)
    setEditingProject(null)
    setDeletingProject(null)
    setFormData(EMPTY_FORM)
    setTasks([])
    setNewTask(EMPTY_TASK)
    setShowTasksSection(false)
  }

  const handleSubmit = async (e) => {
    e.preventDefault()
    setSaving(true)
    const editing = formMode === 'edit'
    try {
      let projectId
      if (editing) {
        await api.put(`/api/projects/${editingProject.id}`, formData)
        projectId = editingProject.id
      } else {
        const response = await api.post('/api/projects', formData)
        projectId = response.data.project_id || response.data.project.id
      }
      const lost = await createTasks(projectId)
      const tasksCreated = tasks.length - lost.length

      closeForms()
      clearContextCaches()
      await fetchProjects()

      const verb = editing ? 'updated' : 'created'
      if (lost.length > 0) {
        error(`Project ${verb}, but ${taskCountText(lost.length)} couldn't be added: ${lost.join(', ')}. Open the project to add ${lost.length === 1 ? 'it' : 'them'} again.`, 10000)
        return
      }
      success(tasksCreated > 0
        ? `Project ${verb}, with ${taskCountText(tasksCreated)} ${editing ? 'added' : ''}`.trim()
        : `Project ${verb}`)
    } catch (err) {
      console.error(`Error ${editing ? 'updating' : 'creating'} project:`, err)
      error(getApiErrorMessage(err, editing ? "Couldn't save the project. Try again." : "Couldn't create the project. Try again."))
    } finally {
      setSaving(false)
    }
  }

  const handleDeleteProject = async () => {
    setIsDeleting(true)
    try {
      await api.delete(`/api/projects/${deletingProject.id}`)
      const deletedTitle = deletingProject.title
      setDeletingProject(null)
      clearContextCaches()
      await fetchProjects()
      success(`Deleted “${deletedTitle}”`)
    } catch (err) {
      console.error('Error deleting project:', err)
      error(getApiErrorMessage(err, "Couldn't delete the project. Try again."))
    } finally {
      setIsDeleting(false)
    }
  }

  const openCreateForm = () => {
    closeForms()
    setFormMode('create')
  }

  const openEditForm = (project) => {
    setEditingProject(project)
    setFormData({
      title: project.title,
      description: project.description || '',
      technologies: project.technologies || '',
    })
    setFormMode('edit')
  }

  const addTask = () => {
    if (newTask.title.trim()) {
      setTasks([...tasks, { title: newTask.title, description: newTask.description }])
      setNewTask(EMPTY_TASK)
    }
  }

  if (!isAuthenticated) {
    return (
      <div className="page min-h-screen px-4 py-10 md:px-10">
        <EmptyState title="Log in to see your projects" actions={<Button variant="primary" onClick={() => navigate('/login')}>Log in</Button>} />
      </div>
    )
  }

  const nothingYet = !loading && !loadError && projects.length === 0

  return (
    <div className="page min-h-screen px-4 pb-16 pt-5 md:px-10 md:pt-8">
      <div className="mx-auto max-w-[1040px]">
        <header className="flex items-start justify-between gap-4">
          <div className="min-w-0">
            <h1 className="text-heading font-semibold tracking-[-0.01em] text-ink">Projects</h1>
            <p className="mt-1 text-small text-muted">What you are working on. Fuze recommends saved pages for each project.</p>
          </div>
          {!nothingYet && (
            <div className="shrink-0">
              <span className="hidden sm:contents">
                <Button variant="primary" icon={Plus} onClick={openCreateForm}>New project</Button>
              </span>
              <span className="contents sm:hidden">
                <IconButton variant="primary" icon={Plus} label="New project" onClick={openCreateForm} />
              </span>
            </div>
          )}
        </header>

        <section className="mt-6" aria-busy={loading}>
          {loading && projects.length === 0 ? (
            <SkeletonRows count={4} label="Loading your projects" />
          ) : loadError ? (
            <EmptyState title="Couldn't load your projects" actions={<Button icon={RotateCw} onClick={fetchProjects}>Try again</Button>}>
              Fuze couldn&apos;t reach the server. Check your connection, then try again.
            </EmptyState>
          ) : nothingYet ? (
            <EmptyState title="No projects yet" actions={<Button variant="primary" icon={Plus} onClick={openCreateForm}>Create a project</Button>}>
              Describe something you are building, with the technologies it uses. Fuze then recommends saved pages
              that help with it, and you can track its tasks here.
            </EmptyState>
          ) : (
            <List aria-label="Projects">
              {projects.map((project) => (
                <ProjectRow key={project.id} project={project} onEdit={openEditForm} onDelete={setDeletingProject} />
              ))}
            </List>
          )}
        </section>
      </div>

      <ProjectFormDialog
        open={formMode !== null}
        mode={formMode}
        formData={formData}
        onFormChange={setFormData}
        tasks={tasks}
        newTask={newTask}
        onNewTaskChange={setNewTask}
        onAddTask={addTask}
        onRemoveTask={(index) => setTasks(tasks.filter((_, i) => i !== index))}
        showTasks={showTasksSection}
        onToggleTasks={() => setShowTasksSection(!showTasksSection)}
        busy={saving}
        onSubmit={handleSubmit}
        onClose={closeForms}
      />

      <ConfirmDialog
        open={deletingProject !== null}
        busy={isDeleting}
        title="Delete this project?"
        confirmLabel="Delete project"
        onConfirm={handleDeleteProject}
        onCancel={() => setDeletingProject(null)}
      >
        <span className="font-medium text-ink">{deletingProject?.title}</span> and its tasks will be removed. Your saved
        bookmarks stay. This can’t be undone.
      </ConfirmDialog>
    </div>
  )
}

function ProjectRow({ project, onEdit, onDelete }) {
  const technologies = project.technologies
    ? project.technologies.split(',').map((t) => t.trim()).filter(Boolean).join(', ')
    : ''
  return (
    <ListRow className="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-x-4 px-2 py-3">
      <div className="min-w-0">
        <Link
          to={`/projects/${project.id}`}
          className={cx('rounded-sm text-body font-medium text-ink hover:text-accent hover:underline', focusRing)}
        >
          {project.title}
        </Link>
        {project.description && <p className="mt-0.5 line-clamp-2 max-w-[80ch] text-small text-muted">{project.description}</p>}
        <p className="mt-1 flex flex-wrap gap-x-3 text-meta text-faint">
          {technologies && <span>{technologies}</span>}
          {project.created_at && <span>Created {formatSaved(project.created_at)}</span>}
        </p>
      </div>
      <Menu
        label={`More for ${project.title}`}
        size="sm"
        items={[
          { label: 'Edit…', icon: Pencil, onSelect: () => onEdit(project) },
          { label: 'Delete…', icon: Trash2, danger: true, onSelect: () => onDelete(project) },
        ]}
      />
    </ListRow>
  )
}

export default Projects
