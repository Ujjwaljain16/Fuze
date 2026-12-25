import { describe, it, expect, vi, beforeEach } from 'vitest'

vi.mock('../../services/api', () => ({ default: { post: vi.fn() } }))
import api from '../../services/api'
import { clearContextCaches, forgetContextCache, readContextCache, writeContextCache } from '../../services/contextCache'

describe('the context picker cache', () => {
  beforeEach(() => localStorage.clear())

  it('keeps data for ten minutes', () => {
    vi.useFakeTimers()
    expect(readContextCache()).toBeNull()
    writeContextCache({ allProjects: [1] })
    expect(readContextCache()).toEqual({ allProjects: [1] })
    vi.advanceTimersByTime(10 * 60 * 1000 + 1)
    expect(readContextCache()).toBeNull()
    vi.useRealTimers()
  })

  it('survives damaged data', () => {
    localStorage.setItem('fuze_context_data', '{oops')
    expect(readContextCache()).toBeNull()
  })

  it('is cleared even when the server cannot be reached', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    api.post.mockRejectedValue(new Error('offline'))
    writeContextCache({ allProjects: [1] })
    clearContextCaches()
    expect(readContextCache()).toBeNull()
    await vi.waitFor(() => expect(warn).toHaveBeenCalled()) // handled, not an unhandled rejection
    forgetContextCache()
  })
})
