export const hostOf = (url) => {
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return url || ''
  }
}

const instagramHost = (host) => /^(m\.)?instagram\.com$/.test(host)

/** A Reel or post, whose video can be added by hand. The app shares it as /share/<token>. */
export const isInstagramPost = (url) =>
  instagramHost(hostOf(url)) && /\/((reels?|p|tv)\/[\w-]{9,}|share\/[\w-]{6,})/.test(url)

/** Where a bookmark is from, in the words people use for it: "Instagram Reel", else the host. */
export const sourceOf = (url) => {
  const host = hostOf(url)
  if (instagramHost(host) && /\/reels?\/[\w-]{9,}/.test(url)) return 'Instagram Reel'
  if (/^(m\.)?youtube\.com$/.test(host) && /\/shorts\//.test(url)) return 'YouTube Short'
  return host
}

export const formatSaved = (iso, now = new Date()) => {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const options = { day: 'numeric', month: 'short' }
  if (date.getFullYear() !== now.getFullYear()) options.year = 'numeric'
  return date.toLocaleDateString(undefined, options)
}
