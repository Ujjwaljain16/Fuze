import { splitSentences } from './snippetHighlight'

/** Citations grouped by bookmark: two passages of one page are one source, not two rows. */
export const groupSources = (citations) => {
  const groups = new Map()
  citations.forEach((c) => {
    const key = c.bookmark_id ?? c.url
    if (!groups.has(key)) groups.set(key, { key, title: c.title, url: c.url, passages: [] })
    groups.get(key).passages.push({ n: c.n, snippet: c.snippet })
  })
  return [...groups.values()]
}

const MARKER = /\[(\d+)\]/g

/**
 * The answer sentences that cite passage `n`, with the citation markers taken out. A passage's highlight is matched
 * against these, so it marks what the answer took from that passage rather than anything that shares a word with
 * the whole answer.
 */
export const citingText = (answer, n) => {
  if (!answer) return ''
  return answer.split(/\n+/).flatMap((line) => splitSentences(line.replace(/^\s*([-*]|\d+\.)\s+/, '')))
    .filter((sentence) => [...sentence.matchAll(MARKER)].some((m) => Number(m[1]) === n))
    .map((sentence) => sentence.replace(MARKER, '').replace(/\s+([.,;:!?])/g, '$1').trim())
    .join(' ')
}
