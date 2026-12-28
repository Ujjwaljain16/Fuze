import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { ExternalLink, FolderPlus, Plus, RotateCw } from 'lucide-react'
import { useAuth } from '../contexts/AuthContext'
import { useToast } from '../contexts/ToastContext'
import api from '../services/api'
import { useErrorHandler } from '../hooks/useErrorHandler'
import { getSafeHref } from '../utils/urlSafety'
import { applyPipelineEvent, parsePipelineEventType, pipelineEventToast } from '../utils/pipelineEvents'
import OnboardingBanner from '../components/OnboardingBanner'
import { Button } from '../components/ui/Button'
import { cx, focusRing, iconButtonClass } from '../components/ui/classes'
import { List, ListRow } from '../components/ui/List'
import { EmptyState, Skeleton, SkeletonRows } from '../components/ui/States'
import { formatSaved, hostOf } from '../components/bookmarks/format'

const PIPELINE_TOAST_INTERVAL_MS = 10000
// The events can't say which pages the figures already counted, so ask the server again while pages move along.
// Not more often: its answer is cached for 30 seconds, and an import takes hours of a limited number of requests.
const REFRESH_INTERVAL_MS = 60000

const EMPTY_STATS = {
  total_bookmarks: { value: 0, change: '', change_value: 0 },
  active_projects: { value: 0, change: '', change_value: 0 },
  weekly_saves: { value: 0, change: '', change_value: 0 },
  success_rate: { value: 0, change: '', change_value: 0 },
}

// Stages a saved page goes through after it is saved, in order. The keys are the server's.
const PIPELINE = [
  { key: 'scraping', label: 'Reading' },
  { key: 'embedding', label: 'Indexing' },
  { key: 'analyzing', label: 'Analyzing' },
  { key: 'analyzed', label: 'Done' },
  {
    key: 'unreadable',
    label: "Couldn't read",
    hint: 'Pages that could not be fetched: blocked, gone, or behind a login. They stay searchable by title and notes.',
  },
]

const linkClass = cx('rounded-sm text-small font-medium text-accent hover:underline', focusRing)

const Dashboard = () => {
  const { isAuthenticated, user } = useAuth()
  const navigate = useNavigate()
  const { handleError } = useErrorHandler()
  const { addToast } = useToast()

  const [stats, setStats] = useState(EMPTY_STATS)
  const [recentBookmarks, setRecentBookmarks] = useState([])
  const [recentProjects, setRecentProjects] = useState([])
  const [pipelineStats, setPipelineStats] = useState({ scraping: 0, embedding: 0, analyzing: 0, analyzed: 0, unreadable: 0 })
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState(false)

  const fetchedRef = useRef(false) // Prevent double fetch in StrictMode
  const lastToastAtRef = useRef({})

  useEffect(() => {
    if (isAuthenticated && !fetchedRef.current) {
      fetchedRef.current = true
      fetchDashboardData()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isAuthenticated])

  const showSummary = ({ recentBookmarks, recentProjects, stats, pipeline_stats }) => {
    setRecentBookmarks(recentBookmarks || [])
    setRecentProjects(recentProjects || [])
    if (pipeline_stats) setPipelineStats(pipeline_stats)
    setStats(stats || EMPTY_STATS)
  }

  const refreshTimerRef = useRef(null)
  useEffect(() => () => clearTimeout(refreshTimerRef.current), [])

  // Live pipeline events (bookmark.pipeline.<stage>.<status>) relayed by services/realtime.js.
  useEffect(() => {
    const handleRealtimeEvent = (e) => {
      const event = e.detail
      if (!event) return

      setPipelineStats((prev) => applyPipelineEvent(prev, event))
      if (parsePipelineEventType(event.type) && !refreshTimerRef.current) {
        refreshTimerRef.current = setTimeout(async () => {
          refreshTimerRef.current = null
          try {
            const response = await api.get('/api/dashboard/summary', { timeout: 15000 })
            if (response.data) showSummary(response.data)
          } catch (error) {
            console.error('Error refreshing the dashboard:', error) // the next event tries again
          }
        }, REFRESH_INTERVAL_MS)
      }

      const toast = pipelineEventToast(event)
      if (toast) {
        // A bulk import can fail many items at once: one toast per message every few seconds.
        const now = Date.now()
        if (now - (lastToastAtRef.current[toast.message] || 0) > PIPELINE_TOAST_INTERVAL_MS) {
          lastToastAtRef.current[toast.message] = now
          addToast(toast)
        }
      }
    }

    window.addEventListener('fuzeRealtimeEvent', handleRealtimeEvent)
    return () => window.removeEventListener('fuzeRealtimeEvent', handleRealtimeEvent)
  }, [addToast])

  const fetchDashboardData = async () => {
    setLoading(true)
    setLoadError(false)
    try {
      const response = await api.get('/api/dashboard/summary', { timeout: 15000 })

      if (response.data) {
        showSummary(response.data)
      }

      // Emit API key status event for other components (ProtectedRoute, App.jsx)
      if (response.data?.apiKeyStatus) {
        window.dispatchEvent(new CustomEvent('apiKeyStatus', {
          detail: { has_api_key: response.data.apiKeyStatus.has_api_key || false },
        }))
      }
    } catch (error) {
      handleError(error, 'dashboard data')
      setLoadError(true)
    } finally {
      setLoading(false)
    }
  }

  if (!isAuthenticated) {
    return (
      <div className="page min-h-screen px-4 py-10 md:px-10">
        <EmptyState title="Log in to see your dashboard" actions={<Button variant="primary" onClick={() => navigate('/login')}>Log in</Button>} />
      </div>
    )
  }

  const name = user?.username || user?.name
  const nothingYet = !loading && !loadError && stats.total_bookmarks.value === 0 && recentProjects.length === 0

  const figures = [
    { label: 'Bookmarks', value: stats.total_bookmarks.value, change: stats.total_bookmarks.change },
    { label: 'Saved this week', value: stats.weekly_saves.value, change: stats.weekly_saves.change },
    { label: 'Projects', value: stats.active_projects.value, change: stats.active_projects.change },
    { label: 'Fully processed', value: `${Math.round(stats.success_rate.value)}%`, change: stats.success_rate.change },
  ]

  return (
    <div className="page min-h-screen px-4 pb-16 pt-5 md:px-10 md:pt-8">
      <div className="mx-auto max-w-[1040px]">
        <header className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <h1 className="text-heading font-semibold tracking-[-0.01em] text-ink">Dashboard</h1>
            {name && <p className="mt-1 text-small text-muted">Signed in as {name}</p>}
          </div>
          {!nothingYet && (
            <div className="flex shrink-0 flex-wrap items-center gap-2">
              <Button icon={FolderPlus} onClick={() => navigate('/projects')}>Create project</Button>
              <Button variant="primary" icon={Plus} onClick={() => navigate('/save-content')}>Add bookmark</Button>
            </div>
          )}
        </header>

        <div className="mt-6 empty:hidden">
          <OnboardingBanner />
        </div>

        {loading ? (
          <DashboardSkeleton />
        ) : loadError ? (
          <EmptyState title="Couldn't load your dashboard" actions={<Button icon={RotateCw} onClick={fetchDashboardData}>Try again</Button>}>
            Fuze couldn&apos;t reach the server. Check your connection, then try again.
          </EmptyState>
        ) : nothingYet ? (
          <EmptyState
            title="Save your first page"
            actions={(
              <>
                <Button variant="primary" icon={Plus} onClick={() => navigate('/save-content')}>Add bookmark</Button>
                <Link to="/extension/download" className={cx('inline-flex h-9 items-center rounded-md border border-rule-strong bg-field px-4 text-body font-medium text-ink hover:bg-rail', focusRing)}>
                  Install the extension
                </Link>
              </>
            )}
          >
            Fuze reads each page you save so you can search it by meaning, ask questions about it, and get
            recommendations for your projects. Save a link here, or install the extension to save pages while you browse.
          </EmptyState>
        ) : (
          <>
            <dl className="mt-6 grid grid-cols-2 border-y border-rule md:grid-cols-4">
              {figures.map((figure, i) => (
                <div
                  key={figure.label}
                  className={cx('px-2 py-4 md:px-4', i % 2 === 1 && 'border-l border-rule', i >= 2 && 'border-t border-rule md:border-t-0', i === 2 && 'md:border-l')}
                >
                  <dt className="text-small text-muted">{figure.label}</dt>
                  <dd className="mt-1 text-heading font-semibold text-ink tabular-nums">{figure.value}</dd>
                  {figure.change && <dd className="text-meta text-faint">{figure.change}</dd>}
                </div>
              ))}
            </dl>

            <section className="mt-8" aria-labelledby="pipeline-heading">
              <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                <h2 id="pipeline-heading" className="text-body font-semibold text-ink">Saved pages being processed</h2>
                <p className="text-meta text-faint">Counts update as pages move along.</p>
              </div>
              <ol className="mt-3 grid grid-cols-1 gap-px overflow-hidden rounded-md border border-rule bg-rule sm:grid-cols-5">
                {PIPELINE.map((stage) => (
                  <li key={stage.key} className="flex items-baseline justify-between bg-canvas px-3 py-2 sm:block sm:py-2.5" title={stage.hint}>
                    <span className="block text-small text-muted">{stage.label}</span>
                    <span
                      className={cx('block text-body font-semibold tabular-nums sm:text-title', stage.key === 'unreadable' && pipelineStats[stage.key] > 0 ? 'text-warn' : 'text-ink')}
                      data-testid={`pipeline-${stage.key}`}
                    >
                      {pipelineStats[stage.key] ?? 0}
                    </span>
                  </li>
                ))}
              </ol>
            </section>

            <div className="mt-10 grid gap-10 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
              <section aria-labelledby="recent-bookmarks-heading">
                <SectionHeader id="recent-bookmarks-heading" title="Recently saved" to="/bookmarks" linkLabel="All bookmarks" />
                {recentBookmarks.length > 0 ? (
                  <List className="mt-3">
                    {recentBookmarks.map((bookmark) => {
                      const href = getSafeHref(bookmark.url)
                      const title = bookmark.title || hostOf(bookmark.url) || 'Untitled'
                      return (
                        <ListRow key={bookmark.id} className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 px-2 py-2">
                          <div className="min-w-0">
                            <a href={href} target="_blank" rel="noopener noreferrer" title={bookmark.url} className={cx('line-clamp-1 rounded-sm text-body font-medium text-ink hover:text-accent hover:underline', focusRing)}>
                              {title}
                            </a>
                            <p className="mt-0.5 flex gap-3 text-meta text-faint">
                              <span className="truncate">{hostOf(bookmark.url)}</span>
                              {bookmark.saved_at && <span className="shrink-0">{formatSaved(bookmark.saved_at)}</span>}
                            </p>
                          </div>
                          <a href={href} target="_blank" rel="noopener noreferrer" aria-label={`Open ${title}`} title="Open" className={iconButtonClass({ size: 'sm' })}>
                            <ExternalLink aria-hidden="true" className="size-4" />
                          </a>
                        </ListRow>
                      )
                    })}
                  </List>
                ) : (
                  <p className="mt-3 text-body text-muted">
                    No bookmarks yet. <Link to="/save-content" className={linkClass}>Add one</Link>
                  </p>
                )}
              </section>

              <section aria-labelledby="recent-projects-heading">
                <SectionHeader id="recent-projects-heading" title="Projects" to="/projects" linkLabel="All projects" />
                {recentProjects.length > 0 ? (
                  <List className="mt-3">
                    {recentProjects.map((project) => (
                      <ListRow key={project.id} className="px-2 py-2.5">
                        <Link to={`/projects/${project.id}`} className={cx('line-clamp-1 rounded-sm text-body font-medium text-ink hover:text-accent hover:underline', focusRing)}>
                          {project.title}
                        </Link>
                        {project.description && <p className="mt-0.5 line-clamp-2 text-small text-muted">{project.description}</p>}
                        <p className="mt-0.5 text-meta text-faint">
                          {typeof project.task_count === 'number' && `${project.task_count} ${project.task_count === 1 ? 'task' : 'tasks'}, `}
                          created {formatSaved(project.created_at)}
                        </p>
                      </ListRow>
                    ))}
                  </List>
                ) : (
                  <p className="mt-3 text-body text-muted">
                    No projects yet. A project tells Fuze what you are working on, so it can recommend saved pages for it.{' '}
                    <Link to="/projects" className={linkClass}>Create one</Link>
                  </p>
                )}

                <div className="mt-8 border-t border-rule pt-4">
                  <h2 className="text-body font-semibold text-ink">Recommendations</h2>
                  <p className="mt-1 text-small text-muted">Saved pages that match what each of your projects needs.</p>
                  <Link to="/recommendations" className={cx(linkClass, 'mt-2 inline-block')}>See recommendations</Link>
                </div>
              </section>
            </div>
          </>
        )}
      </div>
    </div>
  )
}

function SectionHeader({ id, title, to, linkLabel }) {
  return (
    <div className="flex items-baseline justify-between gap-4">
      <h2 id={id} className="text-body font-semibold text-ink">{title}</h2>
      <Link to={to} className={linkClass}>{linkLabel}</Link>
    </div>
  )
}

function DashboardSkeleton() {
  return (
    <div className="mt-6">
      <div className="grid grid-cols-2 gap-6 border-y border-rule py-4 md:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="space-y-2 px-2">
            <Skeleton className="h-3 w-1/2" />
            <Skeleton className="h-6 w-1/3" />
          </div>
        ))}
      </div>
      <div className="mt-10 grid gap-10 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <SkeletonRows count={5} label="Loading recent bookmarks" />
        <SkeletonRows count={3} label="Loading projects" />
      </div>
    </div>
  )
}

export default Dashboard
