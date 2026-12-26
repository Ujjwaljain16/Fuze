import { describe, it, expect } from 'vitest'
import { cleanSnippet, sentencesToMark, splitSentences, stripMarkdown, terms } from '../../utils/snippetHighlight'

// Real snippets returned by the search endpoint for the seeded account.
const WAL =
  'Write-ahead logging In WAL mode, changes are appended to a separate log file instead of overwriting the database directly. ' +
  'Readers keep reading the old pages while a writer appends. A checkpoint later copies the log back into the main database file. ' +
  'Checkpoints run automatically once the log reaches…'
const COOKBOOK =
  'The offline cookbook A catalogue of caching patterns for service workers: cache-first, network-first, stale-while-revalidate and queued writes. ' +
  'Useful when: You need to pick a caching strategy per request type in an offline-first app. ' +
  'Covers: cache-first; network-first; stale-while-revalidate Key co…'

const marked = (parts) => parts.filter((p) => p.marked).map((p) => p.text)

describe('terms', () => {
  it('drops short and common words and folds simple plurals and -ing forms', () => {
    expect([...terms('How does the token bucket refill its tokens?')].sort()).toEqual(['bucket', 'refill', 'token'])
    expect(terms('Resetting state')).toEqual(new Set(['resett', 'state']))
    expect(terms('resetting')).toEqual(terms('Resetting'))
  })
})

describe('splitSentences', () => {
  it('splits on sentence ends followed by a capital, and keeps abbreviations like e.g. together', () => {
    expect(splitSentences('One here. Two there! e.g. this stays. Three?')).toEqual(['One here.', 'Two there! e.g. this stays.', 'Three?'])
  })
})

describe('sentencesToMark', () => {
  const body = cleanSnippet(WAL, 'Write-ahead logging')

  it('marks only the sentences that share words with the query', () => {
    expect(marked(sentencesToMark(body, 'when does a checkpoint copy the log back'))).toEqual([
      'A checkpoint later copies the log back into the main database file.',
      'Checkpoints run automatically once the log reaches…',
    ])
    expect(marked(sentencesToMark(body, 'what happens to old readers while the database is being written'))).toEqual([
      'Readers keep reading the old pages while a writer appends.',
    ])
  })

  it('keeps every sentence, in order, so the snippet text is unchanged', () => {
    const parts = sentencesToMark(body, 'checkpoint log')
    expect(parts.map((p) => p.text).join(' ')).toBe(body)
  })

  it('marks nothing when no sentence shares a word with the query', () => {
    expect(marked(sentencesToMark(body, 'best pizza in naples'))).toEqual([])
  })

  it('does not count a single shared word when the query has three or more words', () => {
    // "database" is shared with two sentences, but nothing else is.
    expect(marked(sentencesToMark(body, 'pick a database for mobile apps'))).toEqual([])
  })

  it('counts a single shared word when the query is only one or two words', () => {
    const text = 'Local-first software keeps the primary copy on your device. The app stays fast and usable offline. The essay lists seven ideals.'
    expect(marked(sentencesToMark(text, 'offline'))).toEqual(['The app stays fast and usable offline.'])
  })

  it('never marks the whole snippet', () => {
    expect(marked(sentencesToMark('Encyclopedia entry explaining the BM25 ranking function.', 'BM25 ranking'))).toEqual([])
    const allMatch = 'The checkpoint copies the log. The log copies at each checkpoint.'
    expect(marked(sentencesToMark(allMatch, 'checkpoint log copy'))).toEqual([])
  })

  it('keeps only the strongest sentences when every sentence matches', () => {
    const text = 'The log grows. A checkpoint copies the log back.'
    expect(marked(sentencesToMark(text, 'checkpoint log'))).toEqual(['A checkpoint copies the log back.'])
  })

  it('handles empty input', () => {
    expect(sentencesToMark('', 'anything')).toEqual([])
    expect(sentencesToMark(undefined, 'anything')).toEqual([])
    expect(marked(sentencesToMark('Some text here.', ''))).toEqual([])
  })
})

describe('cleanSnippet', () => {
  it('removes the title repeated at the start of a snippet', () => {
    expect(cleanSnippet(WAL, 'Write-ahead logging')).toBe(WAL.slice('Write-ahead logging '.length))
  })

  it('keeps only the page summary when the index notes follow it', () => {
    expect(cleanSnippet(COOKBOOK, 'The offline cookbook')).toBe(
      'A catalogue of caching patterns for service workers: cache-first, network-first, stale-while-revalidate and queued writes.',
    )
  })

  it('leaves the snippet alone when the title does not match exactly', () => {
    expect(cleanSnippet(WAL, 'write-ahead logging')).toBe(WAL)
    expect(cleanSnippet(WAL, 'Write-ahead log')).toBe(WAL)
    expect(cleanSnippet(COOKBOOK, 'Offline cookbook')).toBe(COOKBOOK)
    expect(cleanSnippet(WAL, '')).toBe(WAL)
  })

  it('leaves index notes alone when the title is not in front of them', () => {
    const noTitle = COOKBOOK.slice('The offline cookbook '.length)
    expect(cleanSnippet(noTitle, 'The offline cookbook')).toBe(noTitle)
  })

  it('leaves index notes alone when the marker appears more than once', () => {
    const twice = 'Title Summary here. Useful when: one. Useful when: two.'
    expect(cleanSnippet(twice, 'Title')).toBe('Summary here. Useful when: one. Useful when: two.')
  })

  it('returns the original when nothing readable would remain', () => {
    expect(cleanSnippet('Okapi BM25 ', 'Okapi BM25')).toBe('Okapi BM25 ')
    expect(cleanSnippet('Okapi BM25 —', 'Okapi BM25')).toBe('Okapi BM25 —')
    expect(cleanSnippet('Okapi BM25 … Useful when: tuning ranking.', 'Okapi BM25')).toBe('Okapi BM25 … Useful when: tuning ranking.')
    expect(cleanSnippet('Okapi BM25', 'Okapi BM25')).toBe('Okapi BM25')
  })

  it('handles missing values', () => {
    expect(cleanSnippet(null, 'Title')).toBe('')
    expect(cleanSnippet('Plain snippet.', undefined)).toBe('Plain snippet.')
  })
})

// Seen on the live app (24 Dec 2026): passages are stored as markdown, and the syntax showed in snippets.
const BUILD_YOUR_OWN = 'a=1 | set b=2 | set a=3 | del b | ``` The final state is `a=3`. ### Atomic log updates with checksums Let\'s ignore the first case for now.'
const BYTEBYTEGO = 'Semantics](https://bytebytego.com/guides/delivery-semantics) * [Change Data Capture](https://bytebytego.com/guides/cdc) * [Event Sourcing'
const POSTGRES = '# Postgres Internals 101 - Append-only logs. - Incremental updates. Every write calls `fsync` before it is acknowledged.'

describe('stripMarkdown', () => {
  it('drops code fences, headings and backticks from a real snippet, keeping the words and the code', () => {
    const out = stripMarkdown(BUILD_YOUR_OWN)
    expect(out).not.toMatch(/```|###|`/)
    expect(out).toContain('The final state is a=3.')
    expect(out).toContain('Atomic log updates with checksums')
    expect(out).toContain('a=1 | set b=2')   // pipes inside a code block are content, not a table
  })

  it('keeps link text and drops link syntax, including links cut in half at either edge', () => {
    const out = stripMarkdown(BYTEBYTEGO)
    expect(out).not.toMatch(/\]\(|https?:|[[\]]/)
    expect(out).toBe('Semantics, Change Data Capture, Event Sourcing')
  })

  it('removes heading marks and list markers', () => {
    expect(stripMarkdown(POSTGRES)).toBe(
      'Postgres Internals 101, Append-only logs. Incremental updates. Every write calls fsync before it is acknowledged.')
  })

  it('turns a markdown table into readable cells', () => {
    expect(stripMarkdown('| Mode | Writes | |---|---| | WAL | append | | Rollback | in place |'))
      .toBe('Mode · Writes · WAL · append · Rollback · in place')
  })

  it('turns part of a table, cut off before its separator row, into readable cells', () => {
    expect(stripMarkdown('solutions | Some | Many | Most | | Review Additional system design interview questions | Some | Many | Most | How to approach'))
      .toBe('solutions · Some · Many · Most · Review Additional system design interview questions · Some · Many · Most · How to approach')
    expect(stripMarkdown('Choose a | b when both work.')).toBe('Choose a | b when both work.')
  })

  it('leaves real content alone', () => {
    for (const plain of ['C# and F# compile to IL.', 'Ticket #1 is fixed.', 'Use snake_case names.', 'It is 2 * 3 = 6.',
      'The fast - but risky - path.', 'Okapi BM25 ']) {
      expect(stripMarkdown(plain)).toBe(plain)
    }
    expect(stripMarkdown('Run `a | b` to pipe it.')).toBe('Run a | b to pipe it.')
    expect(stripMarkdown('**Bold** words stay as words.')).toBe('Bold words stay as words.')
  })
})

describe('cleanSnippet on markdown passages', () => {
  it('cleans the markdown after removing the repeated title', () => {
    expect(cleanSnippet('Postgres Internals # Postgres Internals 101 - Append-only logs.', 'Postgres Internals'))
      .toBe('Postgres Internals 101, Append-only logs.')
  })

  it('cleans snippets whose title does not match too', () => {
    expect(cleanSnippet(BYTEBYTEGO, 'Something else')).toBe('Semantics, Change Data Capture, Event Sourcing')
  })

  it('still lets sentences be marked on the cleaned text', () => {
    const marked = sentencesToMark(stripMarkdown(BUILD_YOUR_OWN), 'final state checksums')
    expect(marked.some((s) => s.marked)).toBe(true)
    expect(marked.map((s) => s.text).join(' ')).not.toMatch(/```|###|`/)
  })
})
