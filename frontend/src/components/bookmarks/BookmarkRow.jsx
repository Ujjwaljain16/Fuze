import { useId, useState } from 'react'
import { ChevronDown, Clock, Clapperboard, ExternalLink, NotebookPen, Trash2 } from 'lucide-react'
import { getSafeHref } from '../../utils/urlSafety'
import { unreadableNote } from '../../utils/unreadableBookmark'
import { CATEGORIES } from '../../utils/categories'
import { cx, focusRing, iconButtonClass } from '../ui/classes'
import { formatSaved, hostOf, isInstagramPost, sourceOf } from './format'
import NoteEditor from './NoteEditor'
import VideoUpload from './VideoUpload'
import { ListRow } from '../ui/List'
import { Menu } from '../ui/Menu'

const categoryLabel = (value) =>
  CATEGORIES.find((c) => c.value === value)?.label || value.charAt(0).toUpperCase() + value.slice(1)

/** One bookmark: title (opens the page), where it's from, its note or reading status, category and date. */
export default function BookmarkRow({ bookmark, onDelete, onNoteSaved }) {
  const href = getSafeHref(bookmark.url)
  const host = hostOf(bookmark.url)
  const problem = unreadableNote(bookmark)
  const reading = !problem && !bookmark.has_content && bookmark.scrape_status === 'PENDING'
  const title = bookmark.title || host || 'Untitled'
  const [showProblem, setShowProblem] = useState(false)
  const problemId = useId()
  const [editingNote, setEditingNote] = useState(false)
  const [addingVideo, setAddingVideo] = useState(false)
  const canAddVideo = isInstagramPost(bookmark.url)
  const noteAction = bookmark.description ? 'Edit note' : 'Add a note'

  return (
    <ListRow className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 px-2 py-2 md:grid-cols-[minmax(0,1fr)_128px_88px_auto]">
      <div className="min-w-0">
        <a
          href={href}
          target="_blank"
          rel="noopener noreferrer"
          className={cx('line-clamp-2 rounded-sm text-body font-medium text-ink hover:text-accent hover:underline md:line-clamp-1', focusRing)}
          title={bookmark.url}
        >
          {title}
        </a>
        <div className="mt-0.5 flex min-w-0 items-baseline gap-3 text-meta text-faint">
          <span className="shrink-0">{sourceOf(bookmark.url)}</span>
          {reading && (
            <span className="inline-flex items-center gap-1 whitespace-nowrap">
              <Clock aria-hidden="true" className="size-3 self-center" />
              Still reading this page
            </span>
          )}
          {bookmark.waiting_for_browser && (
            <span
              className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap"
              title="The Fuze extension gets this video's transcript while Chrome is open on your computer"
            >
              <Clock aria-hidden="true" className="size-3 self-center" />
              Waiting for your Chrome
            </span>
          )}
          {problem && (
            <button
              type="button"
              aria-expanded={showProblem}
              aria-controls={problemId}
              onClick={() => setShowProblem((open) => !open)}
              className={cx('inline-flex shrink-0 items-center gap-0.5 self-center whitespace-nowrap rounded-sm text-warn hover:underline', focusRing)}
            >
              Couldn&apos;t read this page
              <ChevronDown aria-hidden="true" className={cx('size-3 motion-safe:transition-transform', showProblem && 'rotate-180')} />
            </button>
          )}
          {!problem && bookmark.needs_note && !editingNote && (
            <button
              type="button"
              onClick={() => setEditingNote(true)}
              className={cx('min-w-0 truncate rounded-sm text-accent hover:underline', focusRing)}
            >
              Not much to go on here. Add why you saved it
            </button>
          )}
          {!problem && !bookmark.needs_note && bookmark.description && (
            <span className="hidden min-w-0 truncate text-muted sm:inline" title={bookmark.description}>{bookmark.description}</span>
          )}
          <span className="shrink-0 md:hidden">{formatSaved(bookmark.saved_at)}</span>
        </div>
        {problem && showProblem && (
          <div className="mt-1 max-w-[68ch] text-small text-muted">
            <p id={problemId} data-testid="unreadable-note">{problem}</p>
            {!editingNote && (
              <button type="button" onClick={() => setEditingNote(true)} className={cx('mt-1 rounded-sm text-accent hover:underline', focusRing)}>
                {noteAction}
              </button>
            )}
            {canAddVideo && !addingVideo && (
              <button type="button" onClick={() => setAddingVideo(true)} className={cx('ml-4 mt-1 rounded-sm text-accent hover:underline', focusRing)}>
                Add the video
              </button>
            )}
          </div>
        )}
        {editingNote && (
          <NoteEditor
            bookmark={bookmark}
            onSaved={(note) => { setEditingNote(false); onNoteSaved?.(bookmark.id, note) }}
            onCancel={() => setEditingNote(false)}
          />
        )}
        {addingVideo && <VideoUpload bookmark={bookmark} onDone={() => setAddingVideo(false)} />}
      </div>

      <span className="hidden truncate text-small text-muted md:block">{bookmark.category ? categoryLabel(bookmark.category) : ''}</span>
      <span className="hidden text-right text-small text-faint tabular-nums md:block">{formatSaved(bookmark.saved_at)}</span>

      <div className="flex items-center gap-0.5">
        <span className="hidden md:contents">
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
        </span>
        <Menu
          label={`More for ${title}`}
          size="sm"
          items={[
            { label: 'Open', icon: ExternalLink, onSelect: () => window.open(href, '_blank', 'noopener,noreferrer') },
            { label: noteAction, icon: NotebookPen, onSelect: () => setEditingNote(true) },
            ...(canAddVideo ? [{ label: 'Add the video', icon: Clapperboard, onSelect: () => setAddingVideo(true) }] : []),
            { label: 'Delete…', icon: Trash2, danger: true, onSelect: () => onDelete(bookmark) },
          ]}
        />
      </div>
    </ListRow>
  )
}
