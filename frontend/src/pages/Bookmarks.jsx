import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { ChevronLeft, ChevronRight, Plus, RotateCw, Search, Trash2 } from 'lucide-react'
import { useAuth } from '../contexts/AuthContext'
import { useToast } from '../contexts/ToastContext'
import api from '../services/api'
import { FILTER_CATEGORIES } from '../utils/categories'
import { Button, IconButton } from '../components/ui/Button'
import { Segmented, SelectField, TextField } from '../components/ui/Field'
import { List } from '../components/ui/List'
import { Menu } from '../components/ui/Menu'
import { ConfirmDialog } from '../components/ui/Dialog'
import { EmptyState, SkeletonRows } from '../components/ui/States'
import BookmarkRow from '../components/bookmarks/BookmarkRow'
import SearchResults from '../components/bookmarks/SearchResults'

const MODES = [
  { value: 'words', label: 'Words' },
  { value: 'meaning', label: 'Meaning' },
]

const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`

const Bookmarks = () => {
  const { isAuthenticated } = useAuth()
  const toast = useToast()
  const navigate = useNavigate()

  const [bookmarks, setBookmarks] = useState([])
  const [total, setTotal] = useState(null)
  // The search and category `total` was counted for, so a count is never shown for a different search.
  const [totalFor, setTotalFor] = useState(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState(false)
  const [searchTerm, setSearchTerm] = useState('')
  const [debouncedSearchTerm, setDebouncedSearchTerm] = useState('')
  const [filter, setFilter] = useState('all')
  const [page, setPage] = useState(1)
  const [totalPages, setTotalPages] = useState(1)

  const [mode, setMode] = useState('words')
  const [semanticQuery, setSemanticQuery] = useState('')
  const [searchedQuery, setSearchedQuery] = useState('')
  const [semanticResults, setSemanticResults] = useState([])
  const [semanticLoading, setSemanticLoading] = useState(false)
  const [semanticError, setSemanticError] = useState('')
  const [semanticNotice, setSemanticNotice] = useState('')

  const [pendingDelete, setPendingDelete] = useState(null)
  const [deleting, setDeleting] = useState(false)

  // Search as the user types, 500ms after they stop.
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearchTerm(searchTerm)
      if (searchTerm !== debouncedSearchTerm) setPage(1)
    }, 500)
    return () => clearTimeout(timer)
  }, [searchTerm, debouncedSearchTerm])

  useEffect(() => {
    if (isAuthenticated) fetchBookmarks()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isAuthenticated, page, debouncedSearchTerm, filter])

  // Answers can arrive out of order (page 1 after page 2): only the latest request may fill the list.
  const latestList = useRef(0)
  const latestSearch = useRef(0)

  // quiet: fill in what changed without the loading state or an error if it fails.
  const fetchBookmarks = async ({ quiet = false } = {}) => {
    const request = ++latestList.current
    try {
      if (!quiet) setLoading(true)
      setLoadError(false)
      const params = {
        page,
        per_page: 10,
        ...(debouncedSearchTerm && { search: debouncedSearchTerm }),
        ...(filter !== 'all' && { category: filter }),
      }
      const response = await api.get('/api/bookmarks', { params })
      if (request !== latestList.current) return
      const list = response.data.bookmarks || []
      if (!list.length && page > 1) {   // the last bookmark of the last page was deleted
        setPage(Math.max(1, Math.min(response.data.pages || 1, page - 1)))
        return
      }
      setBookmarks(list)
      setTotal(response.data.total ?? list.length)
      setTotalFor(`${debouncedSearchTerm}\u0000${filter}`)
      setTotalPages(response.data.pages || 1)
    } catch (error) {
      if (request !== latestList.current) return
      console.error('Error fetching bookmarks:', error)
      if (!quiet) setLoadError(true)
    } finally {
      if (request === latestList.current) setLoading(false)
    }
  }

  // While Fuze still reads a page in this list, show its title and status as soon as they are known.
  const refreshList = useRef(null)
  useEffect(() => {
    refreshList.current = (bookmarkId) => {
      if (bookmarks.some((b) => b.id === bookmarkId && (b.scrape_status === 'PENDING' || b.waiting_for_browser))) fetchBookmarks({ quiet: true })
    }
  })
  useEffect(() => {
    const timers = new Map()
    const onEvent = ({ detail }) => {
      const id = detail?.bookmark_id
      if (!id) return
      clearTimeout(timers.get(id))
      timers.set(id, setTimeout(() => { timers.delete(id); refreshList.current(id) }, 1000))
    }
    window.addEventListener('fuzeRealtimeEvent', onEvent)
    return () => {
      window.removeEventListener('fuzeRealtimeEvent', onEvent)
      timers.forEach(clearTimeout)
    }
  }, [])

  const handleSemanticSearch = async (e) => {
    e.preventDefault()
    const query = semanticQuery.trim()
    if (!query) return
    const request = ++latestSearch.current
    setSemanticLoading(true)
    setSemanticError('')
    setSemanticNotice('')
    setSemanticResults([])
    setSearchedQuery(query)
    try {
      const response = await api.post('/api/search/supabase-semantic', { query: semanticQuery, limit: 8 })
      if (request !== latestSearch.current) return
      setSemanticResults(response.data.results || [])
      if (response.data.source === 'fallback') {
        setSemanticNotice(response.data.message || 'Search by meaning is unavailable, so these results match words instead.')
      }
    } catch {
      if (request !== latestSearch.current) return
      setSemanticError("Search by meaning didn't work. Try again.")
      setSemanticResults([])
    } finally {
      if (request === latestSearch.current) setSemanticLoading(false)
    }
  }

  const clearSemantic = () => {
    latestSearch.current += 1
    setSemanticLoading(false)
    setSemanticQuery('')
    setSearchedQuery('')
    setSemanticResults([])
    setSemanticError('')
    setSemanticNotice('')
  }

  const noteSaved = (id, note) =>
    setBookmarks((list) => list.map((b) => (b.id === id ? { ...b, description: note, needs_note: false } : b)))

  const confirmDelete = async () => {
    const target = pendingDelete
    setDeleting(true)
    try {
      if (target === 'all') {
        await api.delete('/api/bookmarks/all')
        setPage(1)
      } else {
        await api.delete(`/api/bookmarks/${target.id}`)
      }
      setPendingDelete(null)
      fetchBookmarks()
    } catch (error) {
      console.error('Error deleting bookmarks:', error)
      setPendingDelete(null)
      toast.error(target === 'all' ? "Couldn't delete your bookmarks. Try again." : "Couldn't delete the bookmark. Try again.")
    } finally {
      setDeleting(false)
    }
  }

  if (!isAuthenticated) {
    return (
      <div className="page px-4 py-10 md:px-10">
        <EmptyState title="Log in to see your bookmarks" actions={<Button variant="primary" onClick={() => navigate('/login')}>Log in</Button>} />
      </div>
    )
  }

  const narrowed = Boolean(debouncedSearchTerm) || filter !== 'all'
  const showingResults = mode === 'meaning' && Boolean(searchedQuery)
  const firstLoad = loading && total === null

  // A brand-new library has nothing to count or search yet.
  const totalIsCurrent = totalFor === `${debouncedSearchTerm}\u0000${filter}`
  // Only a count for the unfiltered list says the library is empty (not a search that just found nothing).
  const libraryEmpty = total === 0 && !narrowed && !loadError && totalIsCurrent
  let countLine = ''
  // Meaning results carry their own count; the library count would describe a different list.
  if (total !== null && !libraryEmpty && totalIsCurrent && !showingResults) {
    countLine = narrowed ? plural(total, 'match', 'matches') : `${total} saved`
  }

  return (
    <div className="page min-h-screen px-4 pb-16 pt-5 md:px-10 md:pt-8">
      <div className="mx-auto max-w-[1040px]">
        <header className="flex items-start justify-between gap-4">
          <div className="min-w-0">
            <h1 className="text-heading font-semibold tracking-[-0.01em] text-ink">Bookmarks</h1>
            <p className="mt-1 h-5 text-small text-muted" aria-live="polite">{countLine}</p>
          </div>
          {/* An empty library's own empty state carries Add bookmark, and there is nothing to delete. */}
          {!libraryEmpty && (
          <div className="flex shrink-0 items-center gap-2">
            <span className="hidden sm:contents">
              <Button variant="primary" icon={Plus} onClick={() => navigate('/save-content')}>Add bookmark</Button>
            </span>
            <span className="contents sm:hidden">
              <IconButton variant="primary" icon={Plus} label="Add bookmark" onClick={() => navigate('/save-content')} />
            </span>
            <Menu
              label="More bookmark actions"
              items={[{
                label: 'Delete all bookmarks…',
                icon: Trash2,
                danger: true,
                disabled: bookmarks.length === 0,
                onSelect: () => setPendingDelete('all'),
              }]}
            />
          </div>
          )}
        </header>

        {!libraryEmpty && (
        <form
          role="search"
          onSubmit={mode === 'meaning' ? handleSemanticSearch : (e) => e.preventDefault()}
          className="mt-5 grid grid-cols-2 gap-2 md:mt-6 md:flex md:items-center"
        >
          <Segmented label="Search by" options={MODES} value={mode} onChange={setMode} className="order-2 md:order-none" />
          {mode === 'words' ? (
            <TextField
              key="words"
              icon={Search}
              type="search"
              aria-label="Search bookmarks by words in the title, notes, link or page"
              placeholder="Words in the title, notes, link or page"
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              onClear={() => setSearchTerm('')}
              clearLabel="Clear filter"
              className="order-1 col-span-2 md:order-none md:flex-1"
            />
          ) : (
            <TextField
              key="meaning"
              icon={Search}
              type="search"
              enterKeyHint="search"
              aria-label="Describe what you are looking for"
              placeholder="Describe what you are looking for"
              value={semanticQuery}
              onChange={(e) => setSemanticQuery(e.target.value)}
              onClear={clearSemantic}
              clearLabel="Clear search"
              className="order-1 col-span-2 md:order-none md:flex-1"
            />
          )}
          {mode === 'words' ? (
            <SelectField
              aria-label="Category"
              value={filter}
              onChange={(e) => { setFilter(e.target.value); setPage(1) }}
              className="order-3 md:order-none md:w-44"
            >
              {FILTER_CATEGORIES.map((option) => (
                <option key={option.value} value={option.value}>{option.label}</option>
              ))}
            </SelectField>
          ) : (
            <Button type="submit" disabled={semanticLoading || !semanticQuery.trim()} className="order-3 md:order-none">
              {semanticLoading ? 'Searching…' : 'Search'}
            </Button>
          )}
        </form>
        )}

        <section className="mt-5" aria-busy={loading || semanticLoading}>
          {showingResults ? (
            <SemanticSection
              query={searchedQuery}
              loading={semanticLoading}
              error={semanticError}
              notice={semanticNotice}
              results={semanticResults}
            />
          ) : firstLoad ? (
            <SkeletonRows label="Loading your bookmarks" />
          ) : loadError ? (
            <EmptyState
              title="Couldn't load your bookmarks"
              actions={<Button icon={RotateCw} onClick={fetchBookmarks}>Try again</Button>}
            >
              Fuze couldn&apos;t reach the server. Check your connection, then try again.
            </EmptyState>
          ) : bookmarks.length === 0 && !totalIsCurrent ? (
            <SkeletonRows label="Loading your bookmarks" />
          ) : bookmarks.length === 0 ? (
            narrowed ? (
              <EmptyState
                title="No bookmarks match"
                actions={(
                  <Button onClick={() => { setSearchTerm(''); setFilter('all') }}>Clear filters</Button>
                )}
              >
                Nothing matches {debouncedSearchTerm ? <>&ldquo;{debouncedSearchTerm}&rdquo;</> : 'this category'}. To search by what pages are about, switch to Meaning.
              </EmptyState>
            ) : (
              <EmptyState
                title="Nothing saved yet"
                actions={(
                  <>
                    <Button variant="primary" icon={Plus} onClick={() => navigate('/save-content')}>Add bookmark</Button>
                    <Link to="/extension/download" className="inline-flex h-9 items-center rounded-md border border-rule-strong bg-field px-4 text-body font-medium text-ink hover:bg-rail focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent">
                      Install the extension
                    </Link>
                  </>
                )}
              >
                Save a link here, or install the browser extension to save pages while you read them. Saved pages become searchable by words and by meaning.
              </EmptyState>
            )
          ) : (
            <div className={loading ? 'opacity-60 motion-safe:transition-opacity' : 'motion-safe:transition-opacity'}>
              <List aria-label="Bookmarks">
                {bookmarks.map((bookmark) => (
                  <BookmarkRow key={bookmark.id} bookmark={bookmark} onDelete={setPendingDelete} onNoteSaved={noteSaved} />
                ))}
              </List>
              {totalPages > 1 && (
                <nav aria-label="Pages" className="mt-5 flex items-center gap-3">
                  <Button size="sm" icon={ChevronLeft} onClick={() => setPage(page - 1)} disabled={page === 1}>Previous</Button>
                  <span className="text-small text-muted tabular-nums">Page {page} of {totalPages}</span>
                  <Button size="sm" onClick={() => setPage(page + 1)} disabled={page === totalPages}>
                    Next
                    <ChevronRight aria-hidden="true" className="size-4" />
                  </Button>
                </nav>
              )}
            </div>
          )}
        </section>
      </div>

      <ConfirmDialog
        open={pendingDelete !== null}
        busy={deleting}
        title={pendingDelete === 'all' ? `Delete all ${total ?? ''} bookmarks?`.replace('  ', ' ') : 'Delete this bookmark?'}
        confirmLabel={pendingDelete === 'all' ? 'Delete all' : 'Delete'}
        onConfirm={confirmDelete}
        onCancel={() => setPendingDelete(null)}
      >
        {pendingDelete === 'all'
          ? 'Every saved bookmark will be removed. This can’t be undone.'
          : <><span className="font-medium text-ink">{pendingDelete?.title || pendingDelete?.url}</span> will be removed. This can’t be undone.</>}
      </ConfirmDialog>
    </div>
  )
}

function SemanticSection({ query, loading, error, notice, results }) {
  if (loading) return <SkeletonRows count={4} label="Searching" />
  if (error) return <p role="alert" className="py-6 text-body text-danger">{error}</p>
  return (
    <>
      <p className="mb-3 text-small text-muted">
        {plural(results.length, 'result', 'results')} for <span className="text-ink">&ldquo;{query}&rdquo;</span>
      </p>
      {notice && <p role="status" className="mb-3 text-small text-warn">{notice}</p>}
      {results.length > 0 ? (
        <SearchResults results={results} query={query} />
      ) : (
        <EmptyState title="Nothing found">
          No saved page is close to &ldquo;{query}&rdquo;. Try describing it differently, or switch to Words to find the exact words.
        </EmptyState>
      )}
    </>
  )
}

export default Bookmarks
