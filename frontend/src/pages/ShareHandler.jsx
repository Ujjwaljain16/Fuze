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
import { loginPathForShare, usableTitle } from '../utils/shareRedirect'

const ShareHandler = () => {
  const [searchParams] = useSearchParams()
  const navigate = useNavigate()
  const { isAuthenticated, loading: authLoading } = useAuth()
  
  const [sharedUrl, setSharedUrl] = useState('')
  const [sharedTitle, setSharedTitle] = useState('')
  const [sharedText, setSharedText] = useState('')
  const [paramsRead, setParamsRead] = useState(false) // the shared title/text/url have been read from the address
  const [saving, setSaving] = useState(false)
  const [success, setSuccess] = useState(false)
  const [error, setError] = useState('')
  const [previewData, setPreviewData] = useState(null)
  const [extracting, setExtracting] = useState(false)
  const extractedUrlRef = useRef(null) // Track which URL we've already extracted

  // Extract URL from text if it contains a URL
  const extractUrlFromText = (text) => {
    if (!text) return ''
    
    // Try to find URL in text using regex
    // Updated regex to handle:
    // - Standard URLs (http://, https://)
    // - LinkedIn URLs with special characters (urn:li:activity) and encoding
    // - URLs with query parameters, fragments, and encoded characters (%3A, %28, etc.)
    // - URLs at end of text (no trailing space)
    // - URLs with colons in path (like urn:li:activity)
    // Match until we hit whitespace, closing paren without opening, or end of string
    const urlRegex = /(https?:\/\/[^\s)]+(?:\?[^\s)]*)?(?:&[^\s)]*)*)/g
    const matches = text.match(urlRegex)
    
    if (matches && matches.length > 0) {
      // Return the first URL found, but clean it up
      let url = matches[0]
      
      // For LinkedIn feed/update URLs, they can be very long with encoded params
      // Make sure we capture the full URL including all query parameters
      if (url.includes('linkedin.com') && url.includes('urn:li:activity')) {
        // For LinkedIn activity URLs, try to get the complete URL
        // They can have very long encoded query strings
        const linkedInFullMatch = text.match(/https?:\/\/[^\s)]+urn:li:activity[^\s)]*/)
        if (linkedInFullMatch && linkedInFullMatch[0].length > url.length) {
          url = linkedInFullMatch[0]
        }
      }
      
      // Remove trailing punctuation that might have been captured (but keep URL-encoded chars)
      // Only remove if it's actual punctuation, not part of the URL encoding
      url = url.replace(/[.,;!?]+$/, '')
      
      // Remove closing parentheses if URL was in parentheses (but not if it's part of encoding like %29)
      if (url.endsWith(')') && !url.includes('(') && !url.includes('%29')) {
        url = url.slice(0, -1)
      }
      
      return url
    }
    
    // Also check for LinkedIn shortened links (lnkd.in)
    const linkedInShortRegex = /(https?:\/\/lnkd\.in\/[^\s)]+)/g
    const linkedInMatches = text.match(linkedInShortRegex)
    if (linkedInMatches && linkedInMatches.length > 0) {
      return linkedInMatches[0].replace(/[.,;:!?)]+$/, '')
    }
    
    // Special handling for LinkedIn feed/update URLs that might be split across lines or have special formatting
    const linkedInFeedRegex = /https?:\/\/www\.linkedin\.com\/feed\/update\/[^\s)]+/
    const linkedInFeedMatch = text.match(linkedInFeedRegex)
    if (linkedInFeedMatch && linkedInFeedMatch.length > 0) {
      let feedUrl = linkedInFeedMatch[0]
      // Try to extend the match to include the full query string
      const extendedMatch = text.match(new RegExp(feedUrl.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '[^\\s)]*'))
      if (extendedMatch) {
        feedUrl = extendedMatch[0].replace(/[.,;!?)]+$/, '')
      }
      return feedUrl
    }
    
    return ''
  }

  // Extract shared data from URL parameters
  useEffect(() => {
    let url = searchParams.get('url') || ''
    const title = searchParams.get('title') || ''
    const text = searchParams.get('text') || ''

    // Debug: Log what we're receiving (only in dev)
    // Logging removed for production

    // If no URL in url parameter, try to extract from text
    // This handles cases where LinkedIn sends URL in text field
    if (!url && text) {
      const extractedUrl = extractUrlFromText(text)
      if (extractedUrl) {
        url = extractedUrl
      }
    }

    // If still no URL, check if text itself is a URL
    if (!url && text && (text.startsWith('http://') || text.startsWith('https://'))) {
      url = text.trim()
      // For LinkedIn feed URLs, they can be very long - don't truncate
      // Only remove trailing punctuation if it's clearly not part of the URL
      if (!url.includes('urn:li:activity') && !url.includes('%3A')) {
        url = url.replace(/[.,;:!?)]+$/, '')
      }
    }

    // Additional check: Sometimes LinkedIn sends the URL as the title
    if (!url && title && (title.startsWith('http://') || title.startsWith('https://'))) {
      url = title.trim()
      if (!url.includes('urn:li:activity') && !url.includes('%3A')) {
        url = url.replace(/[.,;:!?)]+$/, '')
      }
    }

    // Final check: Try to extract from title if it contains a URL
    if (!url && title) {
      const extractedFromTitle = extractUrlFromText(title)
      if (extractedFromTitle) {
        url = extractedFromTitle
      }
    }

    // Special handling: Check if any parameter contains a LinkedIn feed URL pattern
    // LinkedIn saved posts sometimes send the URL in unexpected places
    if (!url) {
      const allParams = [url, title, text].join(' ')
      const linkedInPattern = /https?:\/\/www\.linkedin\.com\/feed\/update\/urn:li:activity[^\s)]+/
      const linkedInMatch = allParams.match(linkedInPattern)
      if (linkedInMatch) {
        url = linkedInMatch[0]
        // Try to get the full URL including all query parameters
        const fullMatch = allParams.match(new RegExp(linkedInMatch[0].replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '[^\\s)]*'))
        if (fullMatch && fullMatch[0].length > url.length) {
          url = fullMatch[0]
        }
      }
    }

    setSharedUrl(url)
    setSharedTitle(title)
    setSharedText(text)

    // Set basic preview immediately
    if (url) {
      setPreviewData({
        title: title || 'Untitled',
        description: text || '',
        url: url,
        quality_score: 0
      })
    } else if (import.meta.env.DEV) {
      console.warn('ShareHandler - No URL found in any parameter:', { 
        url, 
        title, 
        text,
        'Try extracting manually': extractUrlFromText(text || title || '')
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
        title: previewData?.title || sharedTitle || '',
        description: previewData?.description || sharedText || ''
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
              disabled={saving || extracting || !sharedUrl}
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
