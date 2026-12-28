import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router'
import { Download } from 'lucide-react'
import { useAuth } from '../contexts/AuthContext'
import { useToast } from '../contexts/ToastContext'
import api from '../services/api'
import { getSafeHref } from '../utils/urlSafety'
import { CATEGORIES } from '../utils/categories'
import { usableTitle } from '../utils/shareRedirect'
import { Button } from '../components/ui/Button'
import { buttonClass, cx, focusRing } from '../components/ui/classes'
import { FormField, SelectField, TextAreaField, TextField } from '../components/ui/Field'
import { EmptyState, Skeleton } from '../components/ui/States'

const EMPTY_FORM = { url: '', title: '', description: '', category: 'other', tags: '' }
const EMPTY_STAT = { value: 0 }

const SaveContent = () => {
  const { isAuthenticated } = useAuth()
  const { success, error } = useToast()
  const navigate = useNavigate()
  const [loading, setLoading] = useState(false)
  const [extracting, setExtracting] = useState(false)
  const [checkingDuplicate, setCheckingDuplicate] = useState(false)
  const [duplicateInfo, setDuplicateInfo] = useState(null)
  const [formData, setFormData] = useState(EMPTY_FORM)
  const [stats, setStats] = useState({ total_bookmarks: EMPTY_STAT, weekly_saves: EMPTY_STAT, success_rate: EMPTY_STAT })
  const [statsLoading, setStatsLoading] = useState(true)

  useEffect(() => {
    if (isAuthenticated) {
      fetchStats()
    }
  }, [isAuthenticated])

  const fetchStats = async () => {
    try {
      setStatsLoading(true)
      const response = await api.get('/api/bookmarks/dashboard/stats')
      if (response.data) {
        setStats({
          total_bookmarks: response.data.total_bookmarks || EMPTY_STAT,
          weekly_saves: response.data.weekly_saves || EMPTY_STAT,
          success_rate: response.data.success_rate || EMPTY_STAT,
        })
      }
    } catch (err) {
      console.error('Error fetching stats:', err)
    } finally {
      setStatsLoading(false)
    }
  }

  useEffect(() => {
    // What is shown, and any answer still on its way, is about the address before this one.
    let current = true
    setDuplicateInfo(null)
    setCheckingDuplicate(false)

    const checkDuplicate = async () => {
      if (!formData.url.trim() || formData.url.length < 10) return

      setCheckingDuplicate(true)
      try {
        const response = await api.post('/api/bookmarks/check-duplicate', { url: formData.url })
        if (current) setDuplicateInfo(response.data)
      } catch (err) {
        console.error('Error checking duplicate:', err)
      } finally {
        if (current) setCheckingDuplicate(false)
      }
    }

    const timeoutId = setTimeout(checkDuplicate, 1000)
    return () => {
      current = false
      clearTimeout(timeoutId)
    }
  }, [formData.url])

  const handleInputChange = (e) => {
    const { name, value } = e.target
    setFormData((prev) => ({ ...prev, [name]: value }))
  }

  const extractUrlData = async () => {
    if (!formData.url) {
      error('Enter a URL first')
      return
    }

    setExtracting(true)
    try {
      const response = await api.post('/api/bookmarks/extract-url', { url: formData.url })
      const title = usableTitle(response.data?.title)
      if (title) {
        // Only the title: Notes are the user's own words, and the page text is fetched and indexed anyway.
        setFormData((prev) => ({ ...prev, title }))
        success('Filled in the title from the page')
      } else {
        error(response.data?.message || "Couldn't read the page. Fill in the title yourself.")
      }
    } catch (err) {
      console.error('Error extracting URL data:', err)
      error("Couldn't read the page. Fill in the title yourself.")
    } finally {
      setExtracting(false)
    }
  }

  const handleSubmit = async (e) => {
    e.preventDefault()

    if (!formData.url.trim()) {
      error('URL is required')
      return
    }

    setLoading(true)
    try {
      const bookmarkData = {
        url: formData.url.trim(),
        title: formData.title.trim() || 'Untitled Bookmark',
        description: formData.description.trim(),
        category: formData.category,
        tags: formData.tags.trim(),
      }

      const response = await api.post('/api/bookmarks', bookmarkData)

      if (response.data) {
        if (response.data.wasDuplicate) {
          const duplicateType = response.data.duplicateType || 'exact'
          let message = 'Already saved, so the bookmark was updated'
          if (duplicateType === 'normalized') {
            message = 'Saved before under a slightly different URL, so that bookmark was updated'
          } else if (duplicateType === 'similar') {
            message = 'Saved before with different URL parameters, so that bookmark was updated'
          }
          success(message)
        } else {
          success('Bookmark saved')
        }

        setFormData(EMPTY_FORM)
        fetchStats()
      }
    } catch (err) {
      console.error('Error saving content:', err)
      error(err.response?.data?.message || "Couldn't save the bookmark. Try again.")
    } finally {
      setLoading(false)
    }
  }

  if (!isAuthenticated) {
    return (
      <div className="page min-h-screen px-4 py-10 md:px-10">
        <EmptyState title="Log in to save pages" actions={<Button variant="primary" onClick={() => navigate('/login')}>Log in</Button>} />
      </div>
    )
  }

  const figures = [
    ['Saved', stats.total_bookmarks.value.toLocaleString()],
    ['Saved this week', stats.weekly_saves.value.toLocaleString()],
    ['Fully processed', `${Math.round(stats.success_rate.value)}%`],
  ]

  return (
    <div className="page min-h-screen px-4 pb-16 pt-5 md:px-10 md:pt-8">
      <div className="mx-auto max-w-[1040px]">
        <header>
          <h1 className="text-heading font-semibold tracking-[-0.01em] text-ink">Save a page</h1>
          <p className="mt-1 max-w-[64ch] text-small text-muted">
            Fuze reads the page and indexes it, so search and Ask can find it.
          </p>
        </header>

        <div className="mt-6 grid gap-10 lg:grid-cols-[minmax(0,640px)_1fr]">
          <form onSubmit={handleSubmit} className="space-y-5">
            <FormField label="URL" htmlFor="url">
              <div className="flex flex-col gap-2 sm:flex-row">
                <TextField
                  id="url"
                  name="url"
                  type="url"
                  required
                  className="flex-1"
                  value={formData.url}
                  onChange={handleInputChange}
                  placeholder="https://example.com/article"
                  aria-describedby="duplicate-status"
                />
                <Button onClick={extractUrlData} disabled={extracting || !formData.url}>
                  {extracting ? 'Reading the page…' : 'Fill in from page'}
                </Button>
              </div>
            </FormField>

            <div id="duplicate-status" role="status" className="text-small empty:hidden">
              {checkingDuplicate ? (
                <p className="text-muted">Checking your library…</p>
              ) : duplicateInfo ? (
                duplicateInfo.isDuplicate ? (
                  <p className="rounded-md border border-warn/40 bg-rail px-3 py-2 text-ink">
                    You already saved this page
                    {duplicateInfo.existingBookmark && (
                      <>
                        {' as '}
                        <a
                          href={getSafeHref(duplicateInfo.existingBookmark.url)}
                          target="_blank"
                          rel="noopener noreferrer"
                          className={cx('rounded-sm font-medium text-accent underline', focusRing)}
                        >
                          {duplicateInfo.existingBookmark.title || duplicateInfo.existingBookmark.url}
                        </a>
                      </>
                    )}
                    . Saving again updates it.
                  </p>
                ) : (
                  <p className="text-muted">Not in your library yet.</p>
                )
              ) : null}
            </div>

            <FormField label="Title" htmlFor="title" optional>
              <TextField id="title" name="title" value={formData.title} onChange={handleInputChange} placeholder="The page's title" />
            </FormField>

            <FormField label="Notes" htmlFor="description" optional>
              <TextAreaField id="description" name="description" rows={4} value={formData.description} onChange={handleInputChange} placeholder="Why you are saving it, or what to remember" />
            </FormField>

            <div className="grid gap-5 sm:grid-cols-2">
              <FormField label="Category" htmlFor="category">
                <SelectField id="category" name="category" value={formData.category} onChange={handleInputChange}>
                  {CATEGORIES.map((option) => (
                    <option key={option.value} value={option.value}>{option.label}</option>
                  ))}
                </SelectField>
              </FormField>
              <FormField label="Tags" htmlFor="tags" optional hint="Separate them with commas.">
                <TextField id="tags" name="tags" value={formData.tags} onChange={handleInputChange} placeholder="react, testing" />
              </FormField>
            </div>

            <Button type="submit" variant="primary" disabled={loading}>{loading ? 'Saving…' : 'Save bookmark'}</Button>
          </form>

          <aside className="space-y-8 lg:border-l lg:border-rule lg:pl-8">
            <section aria-labelledby="library-heading">
              <h2 id="library-heading" className="text-small font-semibold text-ink">Your library</h2>
              {statsLoading ? (
                <div role="status" aria-label="Loading library figures" className="mt-3 space-y-2">
                  <Skeleton className="h-4 w-40" />
                  <Skeleton className="h-4 w-32" />
                  <Skeleton className="h-4 w-36" />
                </div>
              ) : (
                <dl className="mt-2 grid grid-cols-[1fr_auto] gap-x-6 gap-y-1 text-small">
                  {figures.map(([label, value]) => (
                    <div key={label} className="contents">
                      <dt className="text-muted">{label}</dt>
                      <dd className="text-right tabular-nums text-ink">{value}</dd>
                    </div>
                  ))}
                </dl>
              )}
            </section>

            <section aria-labelledby="extension-heading">
              <h2 id="extension-heading" className="text-small font-semibold text-ink">Save without leaving the page</h2>
              <p className="mt-1 text-small text-muted">The Chrome extension saves the page you are on in one click.</p>
              <a href="/extension/download" className={cx(buttonClass({ size: 'sm' }), 'mt-3')}>
                <Download aria-hidden="true" className="size-4" />
                Install the extension
              </a>
            </section>
          </aside>
        </div>
      </div>
    </div>
  )
}

export default SaveContent
