import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { CheckSquare, ChevronRight, FolderOpen, Search } from 'lucide-react'
import api from '../services/api'
import { Button } from './ui/Button'
import { cx, focusRing } from './ui/classes'
import { Dialog } from './ui/Dialog'
import { TextField } from './ui/Field'
import { SkeletonRows } from './ui/States'

// Context caching utility
const CONTEXT_CACHE_KEY = 'fuze_context_data'
const CACHE_DURATION = 10 * 60 * 1000 // 10 minutes in milliseconds

const getCachedContextData = () => {
  try {
    const cached = localStorage.getItem(CONTEXT_CACHE_KEY)
    if (!cached) return null

    const data = JSON.parse(cached)
    const now = Date.now()

    // Check if cache is expired
    if (now - data.timestamp > CACHE_DURATION) {
      localStorage.removeItem(CONTEXT_CACHE_KEY)
      return null
    }

    return data.contextData
  } catch (error) {
    console.warn('Error reading context cache:', error)
    localStorage.removeItem(CONTEXT_CACHE_KEY)
    return null
  }
}

const setCachedContextData = (contextData) => {
  try {
    const cacheData = {
      contextData,
      timestamp: Date.now()
    }
    localStorage.setItem(CONTEXT_CACHE_KEY, JSON.stringify(cacheData))
  } catch (error) {
    console.warn('Error caching context data:', error)
  }
}

const clearContextCache = () => {
  localStorage.removeItem(CONTEXT_CACHE_KEY)
}

// Make cache clearing available globally for cache invalidation
window.clearContextCache = clearContextCache

// Add a global function to clear ALL recommendation caches (both client and server)
window.clearAllRecommendationCaches = async () => {
  try {
    // Clear client-side cache
    clearContextCache()

    // Clear server-side caches (this will clear both Redis recommendation and context caches)
    const response = await api.post('/api/recommendations/cache/clear-all-recommendations')
    return response.data
  } catch (error) {
    console.error('Failed to clear all recommendation caches:', error)
    throw error
  }
}


const ROW = 'flex w-full items-start gap-2 rounded-md px-2 py-2 text-left hover:bg-rail'

function Section({ title, children }) {
  return (
    <section className="mt-5 first:mt-0">
      <h3 className="mb-1 text-small font-semibold text-ink">{title}</h3>
      {children}
    </section>
  )
}

const SmartContextSelector = ({ onSelect, onClose }) => {
  const [searchQuery, setSearchQuery] = useState('')
  const [recentItems, setRecentItems] = useState([])
  const [suggestedContexts, setSuggestedContexts] = useState([])
  const [allProjects, setAllProjects] = useState([])
  const [expandedProjects, setExpandedProjects] = useState(new Set())
  const [expandedTasks, setExpandedTasks] = useState(new Set())
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    fetchContextData()
  }, [])

  const fetchContextData = async () => {
    try {
      setLoading(true)

      const cachedData = getCachedContextData()
      if (cachedData) {
        setSuggestedContexts(cachedData.suggestedContexts || [])
        setRecentItems(cachedData.recentItems || [])
        setAllProjects(cachedData.allProjects || [])
        setLoading(false)
        return
      }
      let fetchedSuggestedContexts = []
      let fetchedRecentItems = []
      let fetchedProjects = []

      try {
        const suggestedRes = await api.get('/api/recommendations/suggested-contexts')
        if (suggestedRes.data.success) {
          fetchedSuggestedContexts = suggestedRes.data.contexts || []
          setSuggestedContexts(fetchedSuggestedContexts)
        }
      } catch {
        // Suggested contexts are optional; the rest of the picker works without them.
      }

      const recentRes = await api.get('/api/recommendations/recent-contexts')
      if (recentRes.data.success) {
        fetchedRecentItems = recentRes.data.recent || []
        setRecentItems(fetchedRecentItems)
      }

      const projectsRes = await api.get('/api/projects?include_tasks=true')
      fetchedProjects = projectsRes.data.projects || []
      setAllProjects(fetchedProjects)

      setCachedContextData({
        suggestedContexts: fetchedSuggestedContexts,
        recentItems: fetchedRecentItems,
        allProjects: fetchedProjects,
      })
    } catch (error) {
      console.error('Failed to fetch context data:', error)
    } finally {
      setLoading(false)
    }
  }

  const toggle = (set, setter, key) => {
    const next = new Set(set)
    if (next.has(key)) next.delete(key)
    else next.add(key)
    setter(next)
  }

  const handleSelectContext = (context) => {
    onSelect(context)
    onClose()
  }

  const handleSelectQuickOption = (type) => {
    if (type === 'general') {
      onSelect({ type: 'general', title: 'General Recommendations' })
    } else if (type === 'surprise') {
      onSelect({ type: 'surprise', title: 'Surprise Me!' })
    }
    onClose()
  }

  const filterItems = (items) => {
    if (!searchQuery) return items
    const query = searchQuery.toLowerCase()
    return items.filter((item) =>
      item.title?.toLowerCase().includes(query) ||
      item.description?.toLowerCase().includes(query) ||
      item.technologies?.toLowerCase().includes(query),
    )
  }

  const filteredProjects = filterItems(allProjects)
  const filteredRecent = filterItems(recentItems)

  const taskContext = (task, project) => ({
    type: 'task',
    id: task.id,
    project_id: project.id,
    title: task.title,
    description: task.description,
    projectTitle: project.title,
  })

  const expander = (expanded, onClick, label) => (
    <button
      type="button"
      onClick={onClick}
      aria-expanded={expanded}
      aria-label={label}
      className={cx('mt-1.5 inline-flex size-6 shrink-0 items-center justify-center rounded-sm text-muted hover:bg-rail hover:text-ink', focusRing)}
    >
      <ChevronRight aria-hidden="true" className={cx('size-4 motion-safe:transition-transform', expanded && 'rotate-90')} />
    </button>
  )

  return (
    <Dialog open onClose={onClose} size="md" labelledBy="context-picker-title" title="Get recommendations for" actions={<Button onClick={onClose}>Cancel</Button>}>
      <p>Pick a project, task or subtask, and Fuze finds saved pages that help with it.</p>
      <TextField
        className="mt-4"
        icon={Search}
        aria-label="Filter projects and recent items"
        placeholder="Filter projects and recent items"
        value={searchQuery}
        onChange={(e) => setSearchQuery(e.target.value)}
        onClear={() => setSearchQuery('')}
        clearLabel="Clear filter"
        autoFocus
      />

      <div className="mt-4">
        {loading ? (
          <SkeletonRows count={4} label="Loading your projects" />
        ) : (
          <>
            {!searchQuery && suggestedContexts.length > 0 && (
              <Section title="Pick up where you left off">
                <ul>
                  {suggestedContexts.map((context, idx) => (
                    <li key={idx}>
                      <button type="button" onClick={() => handleSelectContext(context)} className={cx(ROW, focusRing)}>
                        <span className="min-w-0 flex-1">
                          <span className="block text-body font-medium text-ink">{context.title}</span>
                          {(context.subtitle || context.description) && (
                            <span className="block truncate text-small text-muted">{context.subtitle || context.description}</span>
                          )}
                        </span>
                        {context.timeAgo && <span className="shrink-0 text-meta text-faint">{context.timeAgo}</span>}
                      </button>
                    </li>
                  ))}
                </ul>
              </Section>
            )}

            {!searchQuery && filteredRecent.length > 0 && (
              <Section title="Recent">
                <ul>
                  {filteredRecent.slice(0, 5).map((item, idx) => {
                    const Icon = item.type === 'project' ? FolderOpen : CheckSquare
                    return (
                      <li key={idx}>
                        <button type="button" onClick={() => handleSelectContext(item)} className={cx(ROW, focusRing)}>
                          <Icon aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-faint" />
                          <span className="min-w-0 flex-1 text-body text-ink">{item.title}</span>
                          {item.timeAgo && <span className="shrink-0 text-meta text-faint">{item.timeAgo}</span>}
                        </button>
                      </li>
                    )
                  })}
                </ul>
              </Section>
            )}

            <Section title={`Projects (${filteredProjects.length})`}>
              {allProjects.length === 0 ? (
                <p className="text-small text-muted">
                  No projects yet. <Link to="/projects" onClick={onClose} className={cx('rounded-sm text-accent underline', focusRing)}>Create one</Link>, or use one of the options below.
                </p>
              ) : filteredProjects.length === 0 ? (
                <p className="text-small text-muted">No projects match “{searchQuery}”.</p>
              ) : (
                <ul>
                  {filteredProjects.map((project) => {
                    const hasTasks = project.tasks?.length > 0
                    const open = expandedProjects.has(project.id)
                    return (
                      <li key={project.id}>
                        <div className="flex items-start gap-1">
                          {hasTasks
                            ? expander(open, () => toggle(expandedProjects, setExpandedProjects, project.id), `${open ? 'Hide' : 'Show'} tasks for ${project.title}`)
                            : <span className="w-6 shrink-0" />}
                          <button
                            type="button"
                            onClick={() => handleSelectContext({ type: 'project', id: project.id, title: project.title, description: project.description, technologies: project.technologies })}
                            className={cx(ROW, 'flex-1', focusRing)}
                          >
                            <span className="min-w-0 flex-1">
                              <span className="block text-body font-medium text-ink">{project.title}</span>
                              {project.technologies && <span className="block truncate text-meta text-faint">{project.technologies}</span>}
                            </span>
                          </button>
                        </div>
                        {open && hasTasks && (
                          <ul className="ml-7">
                            {project.tasks.map((task) => {
                              const hasSubtasks = task.subtasks?.length > 0
                              const taskOpen = expandedTasks.has(task.id)
                              return (
                                <li key={task.id}>
                                  <div className="flex items-start gap-1">
                                    {hasSubtasks
                                      ? expander(taskOpen, () => toggle(expandedTasks, setExpandedTasks, task.id), `${taskOpen ? 'Hide' : 'Show'} subtasks for ${task.title}`)
                                      : <span className="w-6 shrink-0" />}
                                    <button type="button" onClick={() => handleSelectContext(taskContext(task, project))} className={cx(ROW, 'flex-1 py-1.5', focusRing)}>
                                      <span className="text-body text-ink">{task.title}</span>
                                    </button>
                                  </div>
                                  {taskOpen && hasSubtasks && (
                                    <ul className="ml-14">
                                      {task.subtasks.map((subtask) => (
                                        <li key={subtask.id}>
                                          <button
                                            type="button"
                                            onClick={() => handleSelectContext({
                                              type: 'subtask',
                                              id: subtask.id,
                                              task_id: task.id,
                                              project_id: project.id,
                                              title: subtask.title,
                                              description: subtask.description,
                                              taskTitle: task.title,
                                              projectTitle: project.title,
                                            })}
                                            className={cx(ROW, 'py-1.5', focusRing)}
                                          >
                                            <span className={cx('flex-1 text-small', subtask.completed ? 'text-faint line-through' : 'text-ink')}>{subtask.title}</span>
                                            {subtask.completed && <span className="shrink-0 text-meta text-faint">Done</span>}
                                          </button>
                                        </li>
                                      ))}
                                    </ul>
                                  )}
                                </li>
                              )
                            })}
                          </ul>
                        )}
                      </li>
                    )
                  })}
                </ul>
              )}
            </Section>

            <Section title="Not tied to a project">
              <ul>
                <li>
                  <button type="button" onClick={() => handleSelectQuickOption('general')} className={cx(ROW, focusRing)}>
                    <span>
                      <span className="block text-body font-medium text-ink">General</span>
                      <span className="block text-small text-muted">Based on the technology interests in your profile.</span>
                    </span>
                  </button>
                </li>
                <li>
                  <button type="button" onClick={() => handleSelectQuickOption('surprise')} className={cx(ROW, focusRing)}>
                    <span>
                      <span className="block text-body font-medium text-ink">Surprise me</span>
                      <span className="block text-small text-muted">A more varied mix from what you have saved.</span>
                    </span>
                  </button>
                </li>
              </ul>
            </Section>
          </>
        )}
      </div>
    </Dialog>
  )
}

export default SmartContextSelector
