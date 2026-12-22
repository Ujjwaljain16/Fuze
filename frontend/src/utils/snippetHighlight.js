// Marks the sentences of a search snippet that share words with the query.
// This is plain word overlap (with light stemming), not meaning: a result found by meaning
// but worded differently from the query is shown unmarked.

const STOP = new Set((
  'the and for are but not you your yours with without from into onto over under about after before than then that this these those ' +
  'there their them they what when where which while who whom why how can could should would will shall may might must does did done ' +
  'have has had was were been being its it\'s our ours out off all any each per via just also more most some such only own same very ' +
  'too here let lets use used using get got make made way ways one two thing things like want need know see say said'
).split(' '))

const stem = (word) => {
  if (word.length > 5 && word.endsWith('ing')) return word.slice(0, -3)
  if (word.length > 4 && word.endsWith('ed')) return word.slice(0, -2)
  if (word.length > 3 && word.endsWith('s') && !word.endsWith('ss')) return word.slice(0, -1)
  return word
}

export const terms = (text) => new Set(
  (String(text ?? '').toLowerCase().match(/[a-z0-9]+(?:['-][a-z0-9]+)*/g) || [])
    .filter((w) => w.length >= 3 && !STOP.has(w))
    .map(stem),
)

export const splitSentences = (text) =>
  String(text ?? '').split(/(?<=[.!?…])\s+(?=["“(A-Z0-9])/).filter((s) => s.trim())

/** Returns the snippet's sentences in order, each with `marked` set when it should be highlighted. */
export function sentencesToMark(text, against) {
  const sentences = splitSentences(text)
  const wanted = terms(against)
  if (sentences.length === 0 || wanted.size === 0) return sentences.map((s) => ({ text: s, marked: false }))

  const scores = sentences.map((s) => [...terms(s)].filter((t) => wanted.has(t)).length)
  const best = Math.max(0, ...scores)
  // One shared word in a longer query is usually a coincidence, so those need two.
  const minShared = wanted.size >= 3 ? 2 : 1
  const floor = Math.max(minShared, Math.ceil(best / 2))
  let marked = scores.map((n) => n >= floor)
  if (marked.every(Boolean)) {
    marked = scores.map((n) => n === best)
    // A highlight that covers the whole snippet says nothing, so mark nothing instead.
    if (marked.every(Boolean)) marked = marked.map(() => false)
  }
  return sentences.map((s, i) => ({ text: s, marked: marked[i] }))
}

const INDEX_MARKER = ' Useful when: '
const hasWords = (text) => /[A-Za-z0-9]{3,}/.test(text)

/**
 * Cleans a search snippet for display. Returns the original text unless a rule applies exactly:
 * - a snippet that starts with the bookmark's exact title (then a space) loses that repeated title;
 * - after the title, text that contains " Useful when: " exactly once is the stored page summary
 *   followed by internal index notes, so only the summary is kept.
 * If nothing readable would be left, the original snippet is returned.
 */
export function cleanSnippet(snippet, title) {
  const raw = String(snippet ?? '')
  const name = String(title ?? '')
  if (!name || !raw.startsWith(name) || !/^\s/.test(raw.slice(name.length))) return raw

  const body = raw.slice(name.length).trimStart()
  const at = body.indexOf(INDEX_MARKER)
  const kept = at > 0 && body.indexOf(INDEX_MARKER, at + 1) === -1 ? body.slice(0, at).trim() : body
  return hasWords(kept) ? kept : raw
}
