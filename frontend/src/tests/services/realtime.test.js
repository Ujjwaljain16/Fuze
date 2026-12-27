import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'

vi.mock('../../services/api', () => ({ default: { post: vi.fn() }, baseURL: 'http://api.test' }))
import api from '../../services/api'
import { realtimeClient } from '../../services/realtime'

const opened = []
class FakeEventSource {
  constructor(url) { this.url = url; this.listeners = {}; opened.push(this) }
  addEventListener(type, listener) { this.listeners[type] = listener }
  close() { this.closed = true }
}
const setHidden = (hidden) => {
  Object.defineProperty(document, 'hidden', { configurable: true, value: hidden })
  document.dispatchEvent(new Event('visibilitychange'))
}

describe('the live event stream', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.stubGlobal('EventSource', FakeEventSource)
    opened.length = 0
    localStorage.setItem('user', JSON.stringify({ id: 1, token: 't' }))
    api.post.mockResolvedValue({ data: { ticket: 'abc' } })
  })
  afterEach(() => {
    setHidden(false)
    realtimeClient.disconnect()
    vi.unstubAllGlobals()
    vi.useRealTimers()
  })

  it('does not open after signing out while the ticket was on its way', async () => {
    let answer
    api.post.mockReturnValue(new Promise((resolve) => { answer = resolve }))
    const connecting = realtimeClient.connect()
    realtimeClient.disconnect()
    answer({ data: { ticket: 'abc' } })
    await connecting
    expect(opened).toHaveLength(0)
  })

  it('closes in a tab left in the background and picks up where it was when shown again', async () => {
    await realtimeClient.connect()
    opened[0].listeners['system.connected']({ data: '{}', lastEventId: '5-0' })

    setHidden(true)
    await vi.advanceTimersByTimeAsync(30_000)
    expect(opened[0].closed).toBeUndefined()
    await vi.advanceTimersByTimeAsync(31_000)
    expect(opened[0].closed).toBe(true)

    setHidden(false)
    await vi.advanceTimersByTimeAsync(0)
    expect(opened).toHaveLength(2)
    expect(new URL(opened[1].url).searchParams.get('last_event_id')).toBe('5-0')
  })

  it('starts fresh after signing out and in again', async () => {
    await realtimeClient.connect()
    opened[0].listeners['system.connected']({ data: '{}', lastEventId: '5-0' })
    realtimeClient.signOut()
    await realtimeClient.connect()
    expect(new URL(opened[1].url).searchParams.has('last_event_id')).toBe(false)
  })

  it('stays open when the tab is only left for a moment', async () => {
    await realtimeClient.connect()
    setHidden(true)
    await vi.advanceTimersByTimeAsync(5_000)
    setHidden(false)
    await vi.advanceTimersByTimeAsync(120_000)
    expect(opened).toHaveLength(1)
    expect(opened[0].closed).toBeUndefined()
  })

  it('waits longer each time while a busy server keeps ending the stream', async () => {
    realtimeClient.reconnectDelay = 2000
    await realtimeClient.connect()
    const endAfter = async (ms) => {
      const stream = opened.at(-1)
      stream.onopen()
      await vi.advanceTimersByTimeAsync(ms)
      stream.onerror()
      const wait = realtimeClient.reconnectDelay
      await vi.advanceTimersByTimeAsync(wait)
      return wait
    }
    const waits = [await endAfter(10_000), await endAfter(10_000), await endAfter(10_000)]
    expect(waits[2]).toBeGreaterThan(waits[1])
    expect(waits[1]).toBeGreaterThan(waits[0])
    expect(await endAfter(120_000)).toBeLessThan(waits[0] + 1)   // a stream that lasted starts over
  })
})
