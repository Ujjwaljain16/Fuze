import { splitSentences } from './snippetHighlight'

/** Citations grouped by bookmark: two passages of one page are one source, not two rows. */
export const groupSources = (citations) => {
  const groups = new Map()
  citations.forEach((c) => {
    const key = c.bookmark_id ?? c.url
    if (!groups.has(key)) groups.set(key, { key, title: c.title, url: c.url, passages: [] })
    groups.get(key).passages.push({ n: c.n, label: c.label ?? c.n, snippet: c.snippet })
  })
  return [...groups.values()]
}

const MARKER = /\[(\d+)\]/g

/**
 * The citations with a display number (`label`): 1, 2, 3 in the order the answer first cites them, sorted by it.
 * The server numbers passages as it sent them, so an answer citing only passage 2 would otherwise start at "2".
 * `n` is left as it is: markers in the answer, tooltips and highlights still use it to find the passage.
 */
export const withDisplayNumbers = (answer, citations) => {
  const known = new Set(citations.map((c) => c.n))
  const order = []
  for (const m of (answer || '').matchAll(MARKER)) {
    const n = Number(m[1])
    if (known.has(n) && !order.includes(n)) order.push(n)
  }
  citations.forEach((c) => { if (!order.includes(c.n)) order.push(c.n) })
  const label = new Map(order.map((n, i) => [n, i + 1]))
  return citations.map((c) => ({ ...c, label: label.get(c.n) })).sort((a, b) => a.label - b.label)
}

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
