import { useState } from 'react'
import { Link } from 'react-router'
import { ChevronDown, CircleAlert, ExternalLink, Send } from 'lucide-react'
import api from '../services/api'
import { getSafeHref } from '../utils/urlSafety'
import { citingText, groupSources, withDisplayNumbers } from '../utils/askSources'
import { Button } from './ui/Button'
import { cx, focusRing } from './ui/classes'
import { List, ListRow } from './ui/List'
import { Skeleton } from './ui/States'
import MarkedText from './ui/MarkedText'
import { cleanSnippet } from '../utils/snippetHighlight'
import { hostOf } from './bookmarks/format'

export const MAX_QUESTION_LENGTH = 500
const MIN_QUESTION_LENGTH = 3

const EXAMPLES = [
  'What did I save about tuning Postgres indexes?',
  'Summarise what my bookmarks say about React Server Components',
  'Which articles compare RAG and fine-tuning?',
]

// Errors the API reports as {error, message}; key/quota problems point the user at Settings.
const describeError = (err) => {
  const status = err?.response?.status
  const data = err?.response?.data || {}
  const message = data.message || (status === 429
    ? 'You are asking too quickly. Wait a minute and try again.'
    : 'Could not get an answer right now. Please try again.')
  const needsSettings = data.error === 'gemini_key_required' || data.error === 'gemini_quota_exceeded'
  return { message, needsSettings }
}

/** One numbered citation: opens the bookmark, shows the cited passage on hover or focus. */
const CitationChip = ({ citation }) => (
  <span className="group relative ml-0.5 inline-block align-baseline font-sans">
    <a
      href={getSafeHref(citation.url)}
      target="_blank"
      rel="noopener noreferrer"
      aria-label={`Source ${citation.label}: ${citation.title}`}
      className={cx(
        'inline-flex h-5 min-w-5 items-center justify-center rounded-sm bg-accent-wash px-1 text-meta font-semibold text-accent tabular-nums hover:bg-accent hover:text-on-accent',
        focusRing,
      )}
    >
      {citation.label}
    </a>
    <span
      role="tooltip"
      className="pointer-events-none invisible absolute bottom-full left-1/2 z-20 mb-2 w-72 max-w-[80vw] -translate-x-1/2 rounded-lg border border-rule bg-field p-3 text-left opacity-0 shadow-md group-focus-within:visible group-focus-within:opacity-100 group-hover:visible group-hover:opacity-100 motion-safe:transition-opacity"
    >
      <span className="mb-1 block truncate text-small font-semibold text-ink">{citation.title}</span>
      <span className="block text-small text-muted">{cleanSnippet(citation.snippet, citation.title)}</span>
    </span>
  </span>
)

const LIST_ITEM = /^\s*(?:[-*•]|(\d+)[.)])\s+/

/** Inline text: [n] markers become citations, **bold** becomes bold, `code` becomes code; markers with no citation are dropped. */
const inline = (text, byNumber, keyPrefix) =>
  text.split(/(\[\d+\]|\*\*[^*\n]+\*\*|`[^`\n]+`)/g).map((part, i) => {
    const key = `${keyPrefix}-${i}`
    const marker = /^\[(\d+)\]$/.exec(part)
    if (marker) {
      // The server already drops citations outside the passages it sent; never render a dangling one.
      const citation = byNumber.get(Number(marker[1]))
      return citation ? <CitationChip key={key} citation={citation} /> : null
    }
    if (/^\*\*[^*]+\*\*$/.test(part)) return <strong key={key} className="font-semibold text-ink">{part.slice(2, -2)}</strong>
    if (/^`[^`]+`$/.test(part)) {
      return <code key={key} className="rounded-sm bg-accent-wash px-1 py-0.5 font-mono text-[0.85em] text-ink">{part.slice(1, -1)}</code>
    }
    return part
  })

/** The answer in the reading face: paragraphs and lists the model wrote as markdown, with citations inline. */
const AnswerText = ({ answer, citations }) => {
  const byNumber = new Map(citations.map((c) => [c.n, c]))
  const blocks = []
  for (const line of answer.split('\n')) {
    const item = LIST_ITEM.exec(line)
    const last = blocks[blocks.length - 1]
    if (item) {
      const ordered = Boolean(item[1])
      if (last?.type === 'list' && last.ordered === ordered) last.items.push(line.replace(LIST_ITEM, ''))
      else blocks.push({ type: 'list', ordered, items: [line.replace(LIST_ITEM, '')] })
    } else if (!line.trim()) {
      blocks.push({ type: 'break' })
    } else if (last?.type === 'para') {
      last.lines.push(line)
    } else {
      blocks.push({ type: 'para', lines: [line] })
    }
  }

  return (
    <div className="space-y-4 font-serif text-read text-ink" data-testid="ask-answer">
      {blocks.map((block, i) => {
        if (block.type === 'break') return null
        if (block.type === 'para') {
          return <p key={i} className="whitespace-pre-line">{inline(block.lines.join('\n'), byNumber, i)}</p>
        }
        const ListTag = block.ordered ? 'ol' : 'ul'
        return (
          <ListTag key={i} className={cx('space-y-1 pl-6', block.ordered ? 'list-decimal' : 'list-disc')}>
            {block.items.map((item, j) => <li key={j}>{inline(item, byNumber, `${i}-${j}`)}</li>)}
          </ListTag>
        )
      })}
    </div>
  )
}

const SourceItem = ({ source, answer, defaultOpen = false }) => {
  const [open, setOpen] = useState(defaultOpen)
  const many = source.passages.length > 1
  const label = many ? `${source.passages.length} passages` : 'passage'
  return (
    <ListRow className="grid grid-cols-[2rem_minmax(0,1fr)] gap-x-3 px-2 py-3">
      <span className="pt-px text-small font-semibold text-accent tabular-nums" data-testid="source-numbers">
        {source.passages.map((p) => p.label).join(', ')}
      </span>
      <div className="min-w-0">
        <a
          href={getSafeHref(source.url)}
          target="_blank"
          rel="noopener noreferrer"
          className={cx('inline-flex items-center gap-1.5 rounded-sm text-body font-medium text-ink hover:text-accent hover:underline', focusRing)}
        >
          <span className="break-words">{source.title}</span>
          <ExternalLink aria-hidden="true" className="size-3.5 shrink-0" />
        </a>
        <p className="truncate text-meta text-faint" title={source.url}>{hostOf(source.url) || source.url}</p>
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          className={cx('mt-1 inline-flex items-center gap-1 rounded-sm text-small text-muted hover:text-ink', focusRing)}
        >
          <ChevronDown aria-hidden="true" className={cx('size-3.5 motion-safe:transition-transform', open && 'rotate-180')} />
          {open ? `Hide ${label}` : `Show ${label}`}
        </button>
        {open && source.passages.map((p) => (
          <blockquote key={p.n} className="mt-2 max-w-[68ch] border-l-2 border-rule-strong pl-3 font-serif text-read text-muted">
            {many && <span className="mr-1.5 font-sans text-meta font-semibold text-accent">[{p.label}]</span>}
            <MarkedText text={cleanSnippet(p.snippet, source.title)} against={citingText(answer, p.n)} />
          </blockquote>
        ))}
      </div>
    </ListRow>
  )
}

const AskBookmarks = () => {
  const [question, setQuestion] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [result, setResult] = useState(null)
  const [asked, setAsked] = useState('')

  const trimmed = question.trim()
  const canAsk = !loading && trimmed.length >= MIN_QUESTION_LENGTH && trimmed.length <= MAX_QUESTION_LENGTH

  const ask = async (e) => {
    e?.preventDefault()
    if (!canAsk) return
    setLoading(true)
    setError(null)
    setResult(null)
    setAsked(trimmed)
    try {
      // Retrieval plus a model call can outlast the default 30 s client timeout.
      const response = await api.post('/api/ask', { question: trimmed }, { timeout: 60000 })
      setResult(response.data)
    } catch (err) {
      setError(describeError(err))
    } finally {
      setLoading(false)
    }
  }

  const citations = withDisplayNumbers(result?.answer, result?.citations || [])
  const nothingFound = result && citations.length === 0

  return (
    <div>
      <form onSubmit={ask}>
        <label htmlFor="ask-question" className="block text-body font-medium text-ink">Ask a question</label>
        <textarea
          id="ask-question"
          rows={3}
          value={question}
          maxLength={MAX_QUESTION_LENGTH}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) ask(e)
          }}
          placeholder="What did I save about handling OAuth refresh tokens?"
          aria-describedby="ask-hint"
          className="mt-2 block w-full resize-y rounded-md border border-rule-strong bg-field px-3 py-2 text-body text-ink placeholder:text-faint focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-accent"
        />
        <div className="mt-2 flex items-center justify-between gap-3">
          <span id="ask-hint" className="text-meta text-faint">Enter to ask, Shift+Enter for a new line</span>
          <span className="ml-auto text-meta text-faint tabular-nums">{trimmed.length}/{MAX_QUESTION_LENGTH}</span>
          <Button type="submit" variant="primary" icon={Send} disabled={!canAsk}>
            {loading ? 'Asking…' : 'Ask'}
          </Button>
        </div>
      </form>

      <section className="mt-8" aria-busy={loading}>
        {loading && (
          <div role="status">
            <p className="text-small text-muted">Reading your bookmarks…</p>
            <div className="mt-4 space-y-2.5" aria-hidden="true">
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-11/12" />
              <Skeleton className="h-4 w-4/5" />
              <Skeleton className="h-4 w-2/3" />
            </div>
          </div>
        )}

        {error && !loading && (
          <div role="alert" className="flex items-start gap-3 rounded-md bg-danger-wash px-4 py-3 text-body text-danger">
            <CircleAlert aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
            <div>
              <p>{error.message}</p>
              {error.needsSettings && (
                <Link to="/profile" className={cx('mt-1 inline-block rounded-sm font-medium underline', focusRing)}>
                  Open Settings
                </Link>
              )}
            </div>
          </div>
        )}

        {result && !loading && (
          <article>
            <h2 className="text-title font-semibold text-ink">{asked}</h2>
            <div className="mt-4 max-w-[68ch]">
              {nothingFound ? (
                <p className="whitespace-pre-line text-body text-muted" data-testid="ask-not-found">{result.answer}</p>
              ) : (
                <AnswerText answer={result.answer} citations={citations} />
              )}
            </div>
            {citations.length > 0 && (
              <div className="mt-10">
                <h3 className="text-body font-semibold text-ink">
                  Sources <span className="font-normal text-muted">({result.used_passages} passages read)</span>
                </h3>
                <List className="mt-3" aria-label="Sources">
                  {groupSources(citations).map((source, i) => (
                    <SourceItem key={source.key} source={source} answer={result.answer} defaultOpen={i === 0} />
                  ))}
                </List>
              </div>
            )}
          </article>
        )}

        {!result && !error && !loading && (
          <div>
            <p className="max-w-[60ch] text-body text-muted">
              Ask about anything you have saved.
            </p>
            <p className="mt-5 text-small font-medium text-ink">Try a question like</p>
            <ul className="mt-2 flex flex-col items-start gap-1">
              {EXAMPLES.map((ex) => (
                <li key={ex}>
                  <button
                    type="button"
                    onClick={() => setQuestion(ex)}
                    className={cx('rounded-sm py-1 text-left text-body text-accent hover:underline', focusRing)}
                  >
                    {ex}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>
    </div>
  )
}

export default AskBookmarks
