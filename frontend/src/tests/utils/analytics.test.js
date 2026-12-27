import { describe, it, expect } from 'vitest'
import { pageOnly } from '../../utils/analytics'

describe('what the visitor counter sees', () => {
  it.each([
    ['/share?url=https%3A%2F%2Fsecret.example&text=body', '/share'],
    ['/oauth/callback#access_token=abc', '/oauth/callback'],
    ['/projects/42', '/projects/[id]'],
    ['/bookmarks?search=my+illness', '/bookmarks'],
    ['/', '/'],
  ])('%s is counted as %s', (from, to) => {
    expect(pageOnly({ type: 'pageview', url: `https://fuze.example${from}` })).toEqual({ type: 'pageview', url: `https://fuze.example${to}` })
  })
})
