import { useId, useState } from 'react'
import { ChevronDown, ThumbsDown, ThumbsUp } from 'lucide-react'
import { useToast } from '../../contexts/ToastContext'
import api, { getApiErrorMessage } from '../../services/api'
import { getSafeHref } from '../../utils/urlSafety'
import { cleanSnippet } from '../../utils/snippetHighlight'
import { Button } from '../ui/Button'
import { cx, focusRing } from '../ui/classes'

const hostOf = (url) => {
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return url
  }
}

const pct = (value) => `${Math.round(value)}%`

// The engine returns one of several score shapes; show whichever figures this one carries.
function matchFigures(rec) {
  const a = rec.analysis || {}
  const figures = []
  const add = (label, value, shown) => {
    if (value !== undefined && value !== null && Number.isFinite(Number(value))) figures.push([label, shown ?? pct(value)])
  }
  if (a.text_similarity !== undefined || a.interest_similarity !== undefined) {
    add('Text similarity', a.text_similarity)
    add('Technology overlap', a.tech_overlap)
    add('Interest similarity', a.interest_similarity)
    add('Diversity', a.diversity_score)
  } else if (rec.learning_path_fit !== undefined || rec.project_applicability !== undefined || rec.skill_development !== undefined) {
    add('Learning path fit', rec.learning_path_fit !== undefined ? rec.learning_path_fit * 100 : undefined)
    add('Fits the project', rec.project_applicability !== undefined ? rec.project_applicability * 100 : undefined)
    add('Skill development', rec.skill_development !== undefined ? rec.skill_development * 100 : undefined)
  } else if (rec.algorithm_used !== undefined || rec.confidence !== undefined || a.algorithm_used) {
    add('Confidence', rec.confidence)
    add('Quality', rec.quality_score !== undefined ? (rec.quality_score / 10) * 100 : undefined,
      rec.quality_score !== undefined ? `${Math.round(rec.quality_score)} of 10` : undefined)
    add('Diversity', rec.diversity_score !== undefined ? rec.diversity_score * 100 : undefined)
    add('Novelty', rec.novelty_score !== undefined ? rec.novelty_score * 100 : undefined)
  } else if (a.gemini_technologies !== undefined || a.quality_indicators !== undefined) {
    add('Technology match', a.technology_match)
    add('Content relevance', a.content_relevance)
    add('Similarity', a.semantic_similarity)
    if (a.quality_indicators) add('Completeness', a.quality_indicators.completeness || 0)
  }
  return figures
}

/** One recommended saved page: why it was picked, an optional fit explanation, details and a rating. */
export default function RecommendationCard({ recommendation, onFeedback, selectedContext }) {
  const { success, error } = useToast()
  const id = useId()
  const [showDetails, setShowDetails] = useState(false)
  const [rating, setRating] = useState(null) // 'positive' | 'negative' once saved
  const [ratingInFlight, setRatingInFlight] = useState(false)
  const [showFit, setShowFit] = useState(false)
  const [loadingFit, setLoadingFit] = useState(false)
  const [fitSummary, setFitSummary] = useState(recommendation.context_summary || null)

  const figures = matchFigures(recommendation)
  const technologies = recommendation.analysis?.technologies
  const hasDetails = figures.length > 0 || Array.isArray(technologies)
  const reason = recommendation.reason ? cleanSnippet(recommendation.reason, recommendation.title) : ''

  // One request at a time per card, and a second click on the thumb already chosen does nothing, so a
  // double click cannot store the same opinion twice. The toast says whether it was saved.
  const handleRate = async (type) => {
    if (ratingInFlight || rating === type) return
    setRatingInFlight(true)
    const saved = await onFeedback(recommendation.id, type)
    setRatingInFlight(false)
    if (saved) {
      setRating(type)
      success(type === 'positive' ? 'Marked as helpful' : 'Marked as not relevant')
    } else {
      error("Couldn't save your rating. Try again.")
    }
  }

  const handleExplainFit = async () => {
    if (!selectedContext) {
      error('Choose a context first')
      return
    }
    setLoadingFit(true)
    try {
      const contextData = {
        title: selectedContext.title || '',
        description: selectedContext.description || '',
        technologies: selectedContext.technologies || '',
        user_interests: '',
        project_id: selectedContext.project_id || null,
        task_id: selectedContext.type === 'task' ? selectedContext.id
          : (selectedContext.type === 'subtask' ? selectedContext.task_id : null),
        subtask_id: selectedContext.type === 'subtask' ? selectedContext.id : null,
      }
      const recommendationData = {
        id: recommendation.id,
        title: recommendation.title,
        url: recommendation.url,
        description: recommendation.description || '',
        technologies: recommendation.technologies || [],
        content_type: recommendation.content_type || 'article',
        difficulty: recommendation.difficulty || 'intermediate',
        basic_summary: recommendation.basic_summary || '',
      }
      const response = await api.post('/api/recommendations/generate-context', {
        recommendation_id: recommendation.id,
        recommendation: recommendationData,
        context: contextData,
      })
      if (response.data.success && response.data.context_summary) {
        setFitSummary(response.data.context_summary)
        setShowFit(true)
      } else {
        throw new Error('Failed to generate context')
      }
    } catch (err) {
      console.error('Error generating personalized context:', err)
      error(getApiErrorMessage(err, "Couldn't explain the fit. Try again."))
    } finally {
      setLoadingFit(false)
    }
  }

  const thumb = (type, Icon, label, testId) => (
    <button
      type="button"
      onClick={() => handleRate(type)}
      disabled={ratingInFlight}
      aria-pressed={rating === type}
      aria-label={label}
      title={label}
      data-testid={testId}
      className={cx(
        'inline-flex size-8 items-center justify-center rounded-md border text-muted not-disabled:hover:bg-rail not-disabled:hover:text-ink disabled:opacity-60',
        rating === type ? 'border-accent bg-accent-wash text-accent' : 'border-transparent',
        focusRing,
      )}
    >
      <Icon aria-hidden="true" className="size-4" fill={rating === type ? 'currentColor' : 'none'} />
    </button>
  )

  return (
    <li className="border-b border-rule py-4">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <a
            href={getSafeHref(recommendation.url)}
            target="_blank"
            rel="noopener noreferrer"
            className={cx('rounded-sm text-body font-semibold text-ink hover:text-accent hover:underline', focusRing)}
          >
            {recommendation.title}
          </a>
          <p className="mt-0.5 flex flex-wrap gap-x-3 text-meta text-faint">
            <span className="truncate">{hostOf(recommendation.url)}</span>
            {recommendation.weak_match === true && <span className="text-warn" data-testid="weak-match-tag">Weaker match</span>}
          </p>
        </div>
        <div className="flex shrink-0 gap-1">
          {thumb('positive', ThumbsUp, 'Mark as helpful', 'thumb-up')}
          {thumb('negative', ThumbsDown, 'Mark as not relevant', 'thumb-down')}
        </div>
      </div>

      {recommendation.description && <p className="mt-2 line-clamp-2 max-w-[72ch] text-small text-muted">{recommendation.description}</p>}
      {reason && (
        <p className="mt-2 max-w-[72ch] text-small text-muted">
          <span className="font-medium text-ink">Why it&apos;s here:</span> {reason}
        </p>
      )}
      {recommendation.basic_summary && (
        <p className="mt-2 max-w-[72ch] font-serif text-read text-ink">{recommendation.basic_summary}</p>
      )}

      <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2">
        {fitSummary ? (
          <Disclosure open={showFit} onToggle={() => setShowFit(!showFit)} controls={`${id}-fit`}>How this fits</Disclosure>
        ) : (
          <Button size="sm" onClick={handleExplainFit} disabled={loadingFit || !selectedContext}>
            {loadingFit ? 'Explaining…' : 'Explain how this fits'}
          </Button>
        )}
        {hasDetails && (
          <Disclosure open={showDetails} onToggle={() => setShowDetails(!showDetails)} controls={`${id}-details`}>Match details</Disclosure>
        )}
      </div>

      {fitSummary && showFit && (
        <p id={`${id}-fit`} className="mt-2 max-w-[72ch] border-l-2 border-rule-strong pl-3 text-body text-ink">{fitSummary}</p>
      )}
      {hasDetails && showDetails && (
        <div id={`${id}-details`} className="mt-2 max-w-[560px]">
          {figures.length > 0 && (
            <dl className="grid grid-cols-[1fr_auto] gap-x-6 gap-y-1 text-small">
              {figures.map(([label, value]) => (
                <div key={label} className="contents">
                  <dt className="text-muted">{label}</dt>
                  <dd className="text-right tabular-nums text-ink">{value}</dd>
                </div>
              ))}
            </dl>
          )}
          {Array.isArray(technologies) && (
            <p className="mt-2 text-small text-muted">
              <span className="font-medium text-ink">Technologies:</span>{' '}
              {technologies.length > 0 ? technologies.join(', ') : 'none detected'}
            </p>
          )}
        </div>
      )}
    </li>
  )
}

function Disclosure({ open, onToggle, controls, children }) {
  return (
    <button
      type="button"
      onClick={onToggle}
      aria-expanded={open}
      aria-controls={controls}
      className={cx('inline-flex items-center gap-1 rounded-sm text-small font-medium text-muted hover:text-ink', focusRing)}
    >
      <ChevronDown aria-hidden="true" className={cx('size-4 motion-safe:transition-transform', open && 'rotate-180')} />
      {children}
    </button>
  )
}
