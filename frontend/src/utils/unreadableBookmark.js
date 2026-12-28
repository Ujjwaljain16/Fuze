/**
 * Why a bookmark has no page text, in words the user can act on. A page Fuze could not read used to show up as
 * a bare "Untitled" bookmark with nothing to say what happened or what to do.
 *
 * Returns null for a bookmark that has its text, or whose reading has not finished or failed in some other way.
 */

const SITES = [
  { match: (host) => host === 'linkedin.com' || host.endsWith('.linkedin.com') || host === 'lnkd.in', name: 'LinkedIn' },
]

const hostOf = (url) => {
  try {
    return new URL(url).hostname.toLowerCase()
  } catch {
    return ''
  }
}

const isInstagram = (host) => host === 'instagram.com' || host.endsWith('.instagram.com')

// Reading failed for now (FAILED_FETCH, tried again within a day), for good, or the post is not public (BLOCKED).
const INSTAGRAM = {
  FAILED_FETCH: "Instagram didn't answer, so Fuze will try again later. Until then, add a note with the caption, or download the Reel in Instagram and add the video here.",
  BLOCKED: "This post is private, deleted or can't be shown outside Instagram. Add a note with the caption or what it's about, or add the video if you have it.",
}
INSTAGRAM.FAILED = INSTAGRAM.DISALLOWED =
  "Fuze couldn't read this from Instagram. Add a note with the caption, or download the Reel in Instagram and add the video here."

const WHAT_TO_DO = "Open the page and save it with the Fuze extension while you are looking at it, or paste the text into the notes."

export const unreadableNote = (bookmark) => {
  if (!bookmark || bookmark.has_content) return null

  const host = hostOf(bookmark.url)
  if (isInstagram(host)) return INSTAGRAM[bookmark.scrape_status] || null

  if (bookmark.scrape_status === 'DISALLOWED') {
    const site = SITES.find((s) => s.match(host))
    const who = site ? site.name : 'This site'
    return `${who} doesn't allow automated reading, so Fuze couldn't read this page. ${WHAT_TO_DO}`
  }
  if (bookmark.scrape_status === 'FAILED' || bookmark.scrape_status === 'BLOCKED') {
    return `Fuze couldn't read this page; it may be private, need a login or be gone. ${WHAT_TO_DO}`
  }
  if (bookmark.scrape_status === 'SUCCESS') {
    return `Fuze opened this page but found no text on it. ${WHAT_TO_DO}`
  }
  return null
}
