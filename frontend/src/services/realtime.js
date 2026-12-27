/**
 * Unified Real-Time Event Client for FUZE Frontend
 * Manages single SSE connection to /api/realtime/stream with Last-Event-ID replay support
 */

import api, { baseURL } from './api'

// Each open stream holds a server connection and keeps polling Redis, so a tab nobody looks at gives its up.
const HIDDEN_GRACE_MS = 60 * 1000
// A stream that ends sooner than this was refused by a busy server, so the next wait gets longer.
const STABLE_MS = 60 * 1000

class RealtimeClient {
  constructor() {
    this.eventSource = null
    this.lastEventId = null
    this.listeners = new Map()
    this.isConnecting = false
    this.reconnectTimer = null
    this.reconnectDelay = 2000
    this.openedAt = null
    this.attempt = 0 // changes on every connect and disconnect, so a slow connect can tell it is no longer wanted
    this.pauseTimer = null
    this.paused = false
    document.addEventListener('visibilitychange', () => this.followVisibility())
  }

  followVisibility() {
    clearTimeout(this.pauseTimer)
    if (document.hidden) {
      this.pauseTimer = setTimeout(() => {
        this.paused = true
        this.disconnect()
      }, HIDDEN_GRACE_MS)
    } else if (this.paused) {
      this.paused = false
      this.connect() // events missed meanwhile are replayed from lastEventId
    }
  }

  async connect() {
    if (this.eventSource || this.isConnecting || this.paused) return

    const storedUser = localStorage.getItem('user')
    let token = null
    if (storedUser) {
      try {
        const parsed = JSON.parse(storedUser)
        token = parsed?.token || parsed?.access_token
      } catch {
        // Ignore parse error
      }
    }

    if (!token) {
      return
    }

    this.isConnecting = true
    this.attempt += 1
    const { attempt } = this

    // EventSource can't send an Authorization header, so mint a short-lived,
    // single-use ticket via a normal (header-authenticated) request instead
    // of ever putting the actual access token in a URL -- see
    // backend/utils/stream_tickets.py for why.
    let ticket = null
    try {
      const res = await api.post('/api/realtime/stream-ticket')
      ticket = res.data?.ticket
    } catch {
      // Ignore - handled below
    }
    if (attempt !== this.attempt) return // signed out (or paused) while waiting for the ticket

    if (!ticket) {
      this.isConnecting = false
      this.scheduleReconnect()
      return
    }

    const url = new URL(`${baseURL}/api/realtime/stream`)
    url.searchParams.set('ticket', ticket)

    if (this.lastEventId) {
      url.searchParams.set('last_event_id', this.lastEventId)
    }

    try {
      this.eventSource = new EventSource(url.toString(), { withCredentials: true })

      this.eventSource.onopen = () => {
        this.isConnecting = false
        this.openedAt = Date.now()
      }

      this.eventSource.onerror = () => {
        this.isConnecting = false
        if (this.openedAt && Date.now() - this.openedAt >= STABLE_MS) this.reconnectDelay = 2000
        this.openedAt = null
        this.disconnect()
        this.scheduleReconnect()
      }

      // Default event handlers for pipeline & domain events
      const knownEvents = [
        'system.connected',
        'bookmark.pipeline.scraping.started',
        'bookmark.pipeline.scraping.completed',
        'bookmark.pipeline.scraping.failed',
        'bookmark.pipeline.embedding.started',
        'bookmark.pipeline.embedding.completed',
        'bookmark.pipeline.embedding.failed',
        'bookmark.pipeline.analysis.started',
        'bookmark.pipeline.analysis.completed',
        'bookmark.pipeline.analysis.failed',
        'bookmark.domain.created',
        'bookmark.domain.updated',
        'bookmark.domain.deleted'
      ]

      knownEvents.forEach((eventType) => {
        this.eventSource.addEventListener(eventType, (e) => {
          if (e.lastEventId) {
            this.lastEventId = e.lastEventId
          }
          try {
            const parsed = JSON.parse(e.data)
            // Pipeline events carry their type in the body; system events (system.connected)
            // only in the SSE `event:` line. Listeners on the window get it either way.
            const data = parsed && typeof parsed === 'object' && !parsed.type ? { ...parsed, type: eventType } : parsed
            this.notifyListeners(eventType, data)
            window.dispatchEvent(new CustomEvent('fuzeRealtimeEvent', { detail: data }))
          } catch (err) {
            console.warn('Realtime event parse error:', err)
          }
        })
      })

    } catch {
      this.isConnecting = false
      this.scheduleReconnect()
    }
  }

  scheduleReconnect() {
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer)
    this.reconnectTimer = setTimeout(() => {
      this.connect()
    }, this.reconnectDelay)

    this.reconnectDelay = Math.min(this.reconnectDelay * 1.5, 30000)
  }

  subscribe(eventType, callback) {
    if (!this.listeners.has(eventType)) {
      this.listeners.set(eventType, new Set())
    }
    this.listeners.get(eventType).add(callback)

    return () => {
      const callbacks = this.listeners.get(eventType)
      if (callbacks) {
        callbacks.delete(callback)
      }
    }
  }

  notifyListeners(eventType, payload) {
    const callbacks = this.listeners.get(eventType)
    if (callbacks) {
      callbacks.forEach((cb) => {
        try {
          cb(payload)
        } catch (err) {
          console.error(`Error in realtime listener for ${eventType}:`, err)
        }
      })
    }
  }

  disconnect() {
    this.attempt += 1
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer)
      this.reconnectTimer = null
    }

    if (this.eventSource) {
      this.eventSource.close()
      this.eventSource = null
    }
    this.isConnecting = false
  }

  signOut() {
    this.disconnect()
    // The next sign-in loads fresh numbers, and replaying from here would count the same events again.
    this.lastEventId = null
  }
}

export const realtimeClient = new RealtimeClient()
