import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router'
import { RotateCw, X } from 'lucide-react'
import { splitByConfidence } from '../utils/recommendationConfidence'
import { feedbackContext } from '../utils/feedbackContext'
import { generalRequest, parseInterests } from '../utils/generalContext'
import { useAuth } from '../contexts/AuthContext'
import api, { refreshTokenIfNeeded } from '../services/api'
import SmartContextSelector from '../components/SmartContextSelector'
import RecommendationCard from '../components/recommendations/RecommendationCard'
import { Button, IconButton } from '../components/ui/Button'
import { EmptyState, SkeletonRows } from '../components/ui/States'

const CONTEXT_KIND = { project: 'Project', task: 'Task', subtask: 'Subtask' }

// The picker's general options carry fixed titles; these are what the page shows for them.
const contextLabel = (context) => {
  if (context.type === 'general') return 'General, from your interests'
  if (context.type === 'surprise') return 'Surprise me'
  return context.title
}

const Recommendations = () => {
  const { isAuthenticated, user } = useAuth()
  const navigate = useNavigate()
  const [recommendations, setRecommendations] = useState([])
  const [showWeak, setShowWeak] = useState(false)
  const confidence = splitByConfidence(recommendations, showWeak)
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [geminiAvailable, setGeminiAvailable] = useState(false)
  const [engineChecked, setEngineChecked] = useState(false)
  const [showContextSelector, setShowContextSelector] = useState(false)
  const [selectedContext, setSelectedContext] = useState(null)
  const [loadFailed, setLoadFailed] = useState(false)

  // Initial load only checks the engine; recommendations wait until a context is chosen.
  useEffect(() => {
    if (isAuthenticated && user) {
      checkGeminiStatus()
      setLoading(false)
    }
  }, [isAuthenticated, user])

  useEffect(() => {
    if (!isAuthenticated || !user) return

    const tokenRefreshInterval = setInterval(() => {
      refreshTokenIfNeeded()
    }, 5 * 60 * 1000)

    return () => clearInterval(tokenRefreshInterval)
  }, [isAuthenticated, user])

  const checkGeminiStatus = async () => {
    try {
      const response = await api.get('/api/recommendations/status')
      setGeminiAvailable(response.data.unified_orchestrator_available || false)
    } catch (error) {
      console.error('Error checking unified orchestrator status:', error)
      setGeminiAvailable(false)
    } finally {
      setEngineChecked(true)
    }
  }

  // The context is a parameter because handleContextSelect runs before the new state is visible to this closure.
  const fetchRecommendations = async (context = selectedContext) => {
    if (!isAuthenticated || !context) return

    setLoading(true)
    setLoadFailed(false)

    try {
      await refreshTokenIfNeeded()

      const endpoint = '/api/recommendations/unified-orchestrator'
      let data = {}

      if (context.type === 'general' || context.type === 'surprise') {
        // Ask for what the user said they are into (profile technology interests), not a fixed sentence.
        let interests = []
        try {
          const profile = await api.get('/api/profile')
          interests = parseInterests(profile.data?.technology_interests)
        } catch (profileError) {
          console.warn('Could not read technology interests; using a generic request', profileError)
        }
        const { title, description, technologies, interests: searchEach } = generalRequest(context.type, interests)
        const surprise = context.type === 'surprise'
        data = {
          title,
          description,
          technologies,
          ...(searchEach ? { interests: searchEach } : {}),
          max_recommendations: 10,
          engine_preference: 'auto',
          diversity_weight: surprise ? 0.5 : 0.3,
          quality_threshold: surprise ? 7 : 6,
          include_global_content: true,
          enhance_with_gemini: geminiAvailable,
        }
      } else if (context.type === 'project') {
        data = {
          title: context.title,
          description: context.description || '',
          technologies: context.technologies || '',
          project_id: context.id,
          max_recommendations: 10,
          engine_preference: 'auto',
          diversity_weight: 0.3,
          quality_threshold: 6,
          include_global_content: true,
          enhance_with_gemini: geminiAvailable,
        }
      } else if (context.type === 'task') {
        data = {
          title: context.title,
          description: context.description || '',
          technologies: context.technologies || '',
          project_id: context.project_id,
          task_id: context.id,
          max_recommendations: 10,
          engine_preference: 'auto',
          diversity_weight: 0.3,
          quality_threshold: 6,
          include_global_content: true,
          enhance_with_gemini: geminiAvailable,
        }
      } else if (context.type === 'subtask') {
        data = {
          title: context.title,
          description: context.description || '',
          technologies: context.technologies || '',
          project_id: context.project_id,
          task_id: context.task_id,
          subtask_id: context.id,
          max_recommendations: 10,
          engine_preference: 'auto',
          diversity_weight: 0.3,
          quality_threshold: 6,
          include_global_content: true,
          enhance_with_gemini: geminiAvailable,
        }
      }

      const response = await api.post(endpoint, data)

      if (response.data.recommendations) {
        setRecommendations(response.data.recommendations)
        setShowWeak(false)
      } else {
        setRecommendations([])
      }
    } catch (error) {
      console.error('Error fetching recommendations:', error)
      setRecommendations([])
      setLoadFailed(true)
    } finally {
      setLoading(false)
    }
  }

  const handleRefresh = async () => {
    if (!selectedContext) return
    setRefreshing(true)
    await fetchRecommendations()
    setRefreshing(false)
  }

  const handleContextSelect = async (context) => {
    setSelectedContext(context)
    setShowContextSelector(false)
    await fetchRecommendations(context)
  }

  const handleFeedback = async (recommendationId, feedbackType) => {
    try {
      await api.post('/api/recommendations/feedback', {
        recommendation_id: recommendationId,
        feedback_type: feedbackType,
        feedback_data: {
          timestamp: new Date().toISOString(),
          source: 'recommendations_page',
          ...feedbackContext(selectedContext, recommendations, recommendationId),
        },
      })
      return true
    } catch (error) {
      console.error('Error submitting feedback:', error)
      return false
    }
  }

  if (!isAuthenticated) {
    return (
      <div className="page min-h-screen px-4 py-10 md:px-10">
        <EmptyState title="Log in to see recommendations" actions={<Button variant="primary" onClick={() => navigate('/login')}>Log in</Button>} />
      </div>
    )
  }

  const openPicker = () => setShowContextSelector(true)

  let body
  if (loading) {
    body = <SkeletonRows count={5} label="Finding saved pages for this context" />
  } else if (!selectedContext) {
    body = (
      <EmptyState title="Choose what to get recommendations for" actions={<Button variant="primary" onClick={openPicker}>Select context</Button>}>
        Pick one of your projects, a task or a subtask, and Fuze lists the saved pages that help with it. You can also
        ask for something general, based on your interests.
      </EmptyState>
    )
  } else if (loadFailed) {
    body = (
      <EmptyState title="Couldn't load recommendations" actions={<Button icon={RotateCw} onClick={handleRefresh}>Try again</Button>}>
        Fuze couldn&apos;t reach the server. Check your connection, then try again.
      </EmptyState>
    )
  } else if (recommendations.length === 0) {
    body = (
      <EmptyState
        title="No saved pages fit this yet"
        actions={(
          <>
            <Button icon={RotateCw} onClick={handleRefresh}>Refresh</Button>
            <Button onClick={openPicker}>Change context</Button>
          </>
        )}
      >
        Save pages about this topic, or pick a different project or task.
      </EmptyState>
    )
  } else {
    body = (
      <>
        <ul aria-label="Recommended pages">
          {confidence.visible.map((rec) => (
            <RecommendationCard key={rec.id} recommendation={rec} onFeedback={handleFeedback} selectedContext={selectedContext} />
          ))}
        </ul>
        {confidence.weakCount > 0 && (
          <div className="mt-4">
            <Button size="sm" data-testid="toggle-weak-matches" onClick={() => setShowWeak(!showWeak)}>
              {showWeak
                ? 'Hide weaker matches'
                : `Show ${confidence.weakCount} weaker ${confidence.weakCount === 1 ? 'match' : 'matches'}`}
            </Button>
            {!showWeak && (
              <p className="mt-2 text-small text-muted">
                These are close in topic, but the saved page does not clearly relate to this context.
              </p>
            )}
          </div>
        )}
      </>
    )
  }

  return (
    <div className="page min-h-screen px-4 pb-16 pt-5 md:px-10 md:pt-8">
      <div className="mx-auto max-w-[880px]">
        <header className="flex items-start justify-between gap-4">
          <div className="min-w-0">
            <h1 className="text-heading font-semibold tracking-[-0.01em] text-ink">Recommendations</h1>
            <p className="mt-1 text-small text-muted">Saved pages that help with what you are working on.</p>
          </div>
          {selectedContext && !loading && (
            <Button icon={RotateCw} onClick={handleRefresh} disabled={refreshing} className="shrink-0">
              {refreshing ? 'Refreshing…' : 'Refresh'}
            </Button>
          )}
        </header>

        {selectedContext && (
          <div className="mt-6 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-md border border-rule bg-field px-3 py-2">
            <div className="min-w-0 flex-1">
              <p className="text-meta text-faint">{CONTEXT_KIND[selectedContext.type] || 'For'}</p>
              <p className="truncate text-body font-medium text-ink">{contextLabel(selectedContext)}</p>
              {selectedContext.technologies && <p className="truncate text-small text-muted">{selectedContext.technologies}</p>}
            </div>
            <div className="flex items-center gap-1">
              <Button size="sm" onClick={openPicker}>Change context</Button>
              <IconButton size="sm" icon={X} label="Clear context" onClick={() => setSelectedContext(null)} />
            </div>
          </div>
        )}

        {engineChecked && !geminiAvailable && (
          <p className="mt-3 text-small text-muted" role="status">
            Gemini isn&apos;t available right now, so recommendations come without its extra analysis.
          </p>
        )}

        <section className="mt-6" aria-busy={loading}>{body}</section>
      </div>

      {showContextSelector && (
        <SmartContextSelector onSelect={handleContextSelect} onClose={() => setShowContextSelector(false)} />
      )}
    </div>
  )
}

export { RecommendationCard }
export default Recommendations
