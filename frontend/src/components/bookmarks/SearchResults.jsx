import { ExternalLink } from 'lucide-react'
import { getSafeHref } from '../../utils/urlSafety'
import { cleanSnippet } from '../../utils/snippetHighlight'
import MarkedText from '../ui/MarkedText'
import { cx, focusRing, iconButtonClass } from '../ui/classes'
import { List, ListRow } from '../ui/List'
import { hostOf } from './format'

/** A snippet in the reading face, with the sentences that share words with the query marked. */
export function HighlightedSnippet({ text, query, className }) {
  return (
    <p className={cx('font-serif text-read text-muted', className)}>
      <MarkedText text={text} against={query} />
    </p>
  )
}

/** Results of a search by meaning, in the order the server ranked them. */
export default function SearchResults({ results, query }) {
  return (
    <List>
      {results.map((result, index) => {
        const href = getSafeHref(result.url)
        const title = result.title || hostOf(result.url) || 'Untitled'
        const snippet = result.content_snippet ? cleanSnippet(result.content_snippet, result.title) : ''
        return (
          <ListRow key={result.id ?? index} className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 px-2 py-4">
            <div className="min-w-0">
              <a
                href={href}
                target="_blank"
                rel="noopener noreferrer"
                title={result.url}
                className={cx('rounded-sm text-body font-medium text-ink hover:text-accent hover:underline', focusRing)}
              >
                {title}
              </a>
              <p className="mt-0.5 text-meta text-faint">{hostOf(result.url)}</p>
              {snippet && <HighlightedSnippet text={snippet} query={query} className="mt-2 max-w-[68ch]" />}
            </div>
            <a
              href={href}
              target="_blank"
              rel="noopener noreferrer"
              aria-label={`Open ${title}`}
              title="Open"
              className={iconButtonClass({ size: 'sm' })}
            >
              <ExternalLink aria-hidden="true" className="size-4" />
            </a>
          </ListRow>
        )
      })}
    </List>
  )
}
