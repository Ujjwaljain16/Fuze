/**
 * Where a signed-out share goes after sign-in. The phone's share sheet opens /share?title=...&text=...&url=...;
 * if the user is not signed in yet, all three must survive the trip through the login page (including a Google
 * sign-in), not just the link: the shared text is what makes a post searchable when the page itself cannot be read.
 */

// A URL has a practical length limit (and a login redirect carries it twice over); a shared post's text can be long.
export const MAX_SHARED_TEXT = 2000

// Marks a share that went through the login page (or Google's), where going "back" would not leave Fuze.
export const AFTER_LOGIN = 'after_login'

/** "/share?url=...&title=...&text=..." with only the parts that exist. */
export const buildSharePath = ({ url, title, text } = {}) => {
  const params = new URLSearchParams()
  if (url) params.set('url', url)
  if (title) params.set('title', title)
  if (text) params.set('text', String(text).slice(0, MAX_SHARED_TEXT))
  const query = params.toString()
  return query ? `/share?${query}` : '/share'
}

/**
 * "/login?redirect=<the share path, encoded as one value>". The share path has its own "?" and "&", so it has to be
 * encoded whole: left raw, "&title=..." would be read as another parameter of the login page.
 */
export const loginPathForShare = (shared) => {
  const path = buildSharePath(shared)
  return `/login?redirect=${encodeURIComponent(path === '/share' ? path : `${path}&${AFTER_LOGIN}=1`)}`
}

/**
 * A title worth using, or ''. The server answers "Untitled" when it could not read a page; that must not beat the
 * title the share came with (a LinkedIn share carries one even though the page itself cannot be read). A title that
 * only names the app says nothing either: without one, the server titles the bookmark once it has read the page.
 */
export const usableTitle = (title) => (title && title.trim() && !['untitled', 'instagram'].includes(title.trim().toLowerCase()) ? title.trim() : '')

const URL_IN_TEXT = /https?:\/\/[^\s<>"]+/gi

/** An address found in a sentence, without the sentence's punctuation. A bracket that the address itself opened
 *  stays: Wikipedia has many, such as /wiki/Rust_(programming_language). */
const trimUrl = (found) => {
  let url = found
  for (;;) {
    const unopened = url.endsWith(')') && url.split(')').length > url.split('(').length
    if (!unopened && !/[.,;:!?'\]}*]$/.test(url)) return url
    url = url.slice(0, -1)
  }
}

/** What was shared besides the link itself: a note to start from. */
export const textWithoutUrl = (text) => (text || '').replace(URL_IN_TEXT, (found) => found.slice(trimUrl(found).length))
  .replace(/[ \t]{2,}/g, ' ').trim()

/** The first web address in shared text, without the punctuation of the sentence around it; '' if there is none. */
export const extractUrl = (text) => {
  const match = text?.match(URL_IN_TEXT)
  return match ? trimUrl(match[0]) : ''
}
