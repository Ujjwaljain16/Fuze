import api from './api'

// What the recommendations context picker last loaded: the user's projects, tasks and suggestions.
const KEY = 'fuze_context_data'
const MAX_AGE_MS = 10 * 60 * 1000

export const readContextCache = () => {
  try {
    const { contextData, timestamp } = JSON.parse(localStorage.getItem(KEY))
    return Date.now() - timestamp < MAX_AGE_MS ? contextData : null
  } catch {
    return null
  }
}

export const writeContextCache = (contextData) => {
  try {
    localStorage.setItem(KEY, JSON.stringify({ contextData, timestamp: Date.now() }))
  } catch {
    // Storage full or blocked: the picker loads everything again next time.
  }
}

export const forgetContextCache = () => localStorage.removeItem(KEY)

/** After a project or task changed: drop the picker's data here and on the server. */
export const clearContextCaches = () => {
  forgetContextCache()
  api.post('/api/recommendations/cache/clear-context').catch((err) => {
    console.warn('Failed to clear server context cache:', err)
  })
}
