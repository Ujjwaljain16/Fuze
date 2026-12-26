import { useState, useEffect, useRef } from 'react'
import { useNavigate, useSearchParams } from 'react-router'
import { useAuth } from '../contexts/AuthContext'
import api from '../services/api'
import { getSafeHref } from '../utils/urlSafety'
import { Check, ExternalLink, Loader2 } from 'lucide-react'
import { Button } from '../components/ui/Button'
import { cx, focusRing } from '../components/ui/classes'
import { Skeleton } from '../components/ui/States'
import Loader from '../components/Loader'
import { FormField, TextAreaField } from '../components/ui/Field'
import { extractUrl, loginPathForShare, textWithoutUrl, usableTitle } from '../utils/shareRedirect'

const ShareHandler = () => {
  const [searchParams] = useSearchParams()
  const navigate = useNavigate()
  const { isAuthenticated, loading: authLoading } = useAuth()
  
  const [sharedUrl, setSharedUrl] = useState('')
  const [sharedTitle, setSharedTitle] = useState('')
  const [sharedText, setSharedText] = useState('')
  const [note, setNote] = useState('')
  const [paramsRead, setParamsRead] = useState(false) // the shared title/text/url have been read from the address
  const [saving, setSaving] = useState(false)
  const [success, setSuccess] = useState(false)
  const [error, setError] = useState('')
  const [previewData, setPreviewData] = useState(null)
  const [extracting, setExtracting] = useState(false)
  const extractedUrlRef = useRef(null) // Track which URL we've already extracted

  // Extract shared data from URL parameters
  useEffect(() => {
    const title = searchParams.get('title') || ''
    const text = searchParams.get('text') || ''

    // LinkedIn and others put the link in the text or the title.
    const url = searchParams.get('url') || extractUrl(text) || extractUrl(title)

    setSharedUrl(url)
    setSharedTitle(title)
    setSharedText(text)
    setNote(textWithoutUrl(text))

    // Set basic preview immediately
    if (url) {
      setPreviewData({
        title: title || 'Untitled',
        description: text || '',
        url: url,
        quality_score: 0
      })
    }
    setParamsRead(true)
  }, [searchParams])

  // Extract detailed preview once authenticated
  useEffect(() => {
    // Only extract if:
    // 1. User is authenticated
    // 2. We have a URL
    // 3. We're not currently extracting
    // 4. We haven't already extracted this URL
    if (isAuthenticated && sharedUrl && !extracting && extractedUrlRef.current !== sharedUrl) {
      extractedUrlRef.current = sharedUrl // Mark this URL as being extracted
      extractPreview(sharedUrl)
    }
    // Note: We intentionally don't include extracting in deps to prevent re-triggering
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isAuthenticated, sharedUrl])

  // Redirect to login if not authenticated
  // Waits until the shared parameters have been read (otherwise the redirect could go out empty), and carries the
  // title and text as well as the link through the login, so the post is still there afterwards.
  useEffect(() => {
    if (!authLoading && !isAuthenticated && paramsRead) {
      navigate(loginPathForShare({ url: sharedUrl, title: sharedTitle, text: sharedText }), { replace: true })
    }
  }, [isAuthenticated, authLoading, paramsRead, navigate, sharedUrl, sharedTitle, sharedText])

  const extractPreview = async (url) => {
    if (!url || !isAuthenticated) {
      // Reset ref if extraction can't proceed
      if (extractedUrlRef.current === url) {
        extractedUrlRef.current = null
      }
      return
    }

    setExtracting(true)
    setError('')

    try {
      // Try to extract content preview from the URL
      const response = await api.post('/api/bookmarks/extract-url', { url })
      
      if (response.data.success) {
        setPreviewData({
          title: usableTitle(response.data.title) || sharedTitle || 'Untitled',
          description: response.data.description || sharedText || '',
          url: url,
          quality_score: response.data.quality_score || 0
        })
      } else {
        // Fallback to basic preview
        setPreviewData({
          title: sharedTitle || 'Untitled',
          description: sharedText || '',
          url: url,
          quality_score: 0
        })
      }
    } catch (err) {
      console.error('Preview extraction failed:', err)
      // Fallback to basic preview
      setPreviewData({
        title: sharedTitle || 'Untitled',
        description: sharedText || '',
        url: url,
        quality_score: 0
      })
    } finally {
      setExtracting(false)
      // Keep the ref set so we don't extract again for the same URL
    }
  }

  const handleSave = async () => {
    if (!sharedUrl) {
      setError('No URL provided to save')
      return
    }

    if (!isAuthenticated) {
      navigate(loginPathForShare({ url: sharedUrl, title: sharedTitle, text: sharedText }))
      return
    }

    setSaving(true)
    setError('')

    try {
      const bookmarkData = {
        url: sharedUrl,
        // Nothing usable is sent as nothing, so the server names the bookmark once it has read the page.
        title: usableTitle(previewData?.title) || usableTitle(sharedTitle),
        // Only the user's own words: the page's text is stored by the server when it reads the page.
        description: note.trim()
      }

      // Use quick-save endpoint for immediate response
      const response = await api.post('/api/bookmarks/quick-save', bookmarkData)

      if (response.data) {
        setSuccess(true)
        
        // Try to return user to previous app (where they shared from)
        // This works for PWA share targets
        setTimeout(() => {
          // Try to close the window (works if opened as share target)
          if (window.history.length > 1) {
            // If we have history, go back
            window.history.back()
          } else {
            // Otherwise, try to close (may not work if not opened by share)
            window.close()
            // Fallback: navigate to dashboard if close doesn't work
            setTimeout(() => {
              navigate('/dashboard')
            }, 500)
          }
        }, 1000) // Show success message for 1 second before returning
      }
    } catch (err) {
      console.error('Save failed:', err)
      setError(err.response?.data?.message || err.message || 'Failed to save bookmark. Please try again.')
      setSaving(false)
    }
  }

  const handleCancel = () => {
    navigate('/dashboard')
  }

  if (authLoading) {
    return (
      <div className="page flex min-h-screen items-center justify-center">
        <Loader message="Checking your session..." />
      </div>
    )
  }

  if (!sharedUrl && !authLoading) {
    return (
      <div className="page flex min-h-screen items-center justify-center px-4">
        <div className="max-w-[400px]">
          <h1 className="text-title font-semibold text-ink">Nothing to save</h1>
          <p className="mt-2 text-body text-muted">No link came with the share. Share a link from another app to save it here.</p>
          <Button className="mt-5" variant="primary" onClick={handleCancel}>Go to dashboard</Button>
        </div>
      </div>
    )
  }

  const shownUrl = previewData?.url || sharedUrl

  return (
    <div className="page min-h-screen px-4 pb-16 pt-5 md:px-10 md:pt-8">
      <div className="mx-auto max-w-[640px]">
        <h1 className="text-heading font-semibold text-ink">Save to Fuze</h1>
        <p className="mt-1 text-body text-muted">Fuze reads the page after you save it, then you can search it and ask about it.</p>

        <div className="mt-6 border-y border-rule py-5" aria-busy={extracting || undefined}>
          {extracting ? (
            <div className="space-y-2" role="status" aria-label="Reading the link">
              <Skeleton className="h-5 w-3/4" />
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-1/2" />
            </div>
          ) : (
            <>
              {previewData?.title && <h2 className="text-title font-semibold text-ink">{previewData.title}</h2>}
              {previewData?.description && (
                <p className="mt-2 line-clamp-3 font-serif text-read text-ink">{previewData.description}</p>
              )}
              <a
                href={getSafeHref(shownUrl)}
                target="_blank"
                rel="noopener noreferrer"
                className={cx('mt-2 inline-flex max-w-full items-center gap-1 break-all rounded-sm text-small text-accent hover:underline', focusRing)}
              >
                <span className="min-w-0 break-all">{shownUrl}</span>
                <ExternalLink aria-hidden="true" className="size-3.5 shrink-0" />
              </a>
              {previewData?.quality_score > 0 && (
                <p className="mt-2 text-meta text-faint">Content quality {Math.round(previewData.quality_score)} of 10</p>
              )}
            </>
          )}
        </div>

        {!success && (
          <FormField label="Why are you saving this?" optional htmlFor="share-note" className="mt-5"
            hint="A few words help Fuze bring it back when you need it.">
            <TextAreaField id="share-note" rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
          </FormField>
        )}

        {success && (
          <div className="mt-5 flex items-start gap-2 text-body text-ink" role="status">
            <Check aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-accent" />
            <p>Saved. Fuze is reading the page now. Taking you back…</p>
          </div>
        )}

        {error && (
          <p className="mt-5 text-body text-danger" role="alert">{error}</p>
        )}

        {!success && (
          <div className="mt-6 flex flex-col gap-2 sm:flex-row">
            <Button
              onClick={handleSave}
              disabled={saving || !sharedUrl}
              variant="primary"
            >
              {saving && <Loader2 aria-hidden="true" className="size-4 animate-spin motion-reduce:animate-none" />}
              {saving ? 'Saving…' : 'Save bookmark'}
            </Button>
            <Button onClick={handleCancel} disabled={saving}>Cancel</Button>
          </div>
        )}
      </div>
    </div>
  )
}

export default ShareHandler
