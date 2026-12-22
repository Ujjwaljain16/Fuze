import { describe, it, expect } from 'vitest'
import { citingText, groupSources } from '../../utils/askSources'

describe('citingText', () => {
  const answer = 'Raise ef_search for recall [1]. IVFFlat is the other option [2]. Both need a rebuild after bulk loads [1][2].'

  it('keeps only the sentences that cite the passage, without their markers', () => {
    expect(citingText(answer, 1)).toBe('Raise ef_search for recall. Both need a rebuild after bulk loads.')
    expect(citingText(answer, 2)).toBe('IVFFlat is the other option. Both need a rebuild after bulk loads.')
  })

  it('does not confuse [1] with [12]', () => {
    expect(citingText('Only the twelfth [12].', 1)).toBe('')
  })

  it('reads list items and lines as separate sentences', () => {
    const list = 'Two options:\n- HNSW gives better recall [1]\n- IVFFlat builds faster [2]'
    expect(citingText(list, 2)).toBe('IVFFlat builds faster')
  })

  it('is empty when nothing cites the passage or there is no answer', () => {
    expect(citingText(answer, 3)).toBe('')
    expect(citingText('', 1)).toBe('')
  })
})

describe('groupSources', () => {
  it('lists a page once with all its passages', () => {
    const groups = groupSources([
      { n: 1, bookmark_id: 5, title: 'A', url: 'u', snippet: 'x' },
      { n: 2, bookmark_id: 5, title: 'A', url: 'u', snippet: 'y' },
    ])
    expect(groups).toHaveLength(1)
    expect(groups[0].passages.map((p) => p.n)).toEqual([1, 2])
  })
})
