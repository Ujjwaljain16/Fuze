import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'

const API = 'https://api.example.com'
const jwtExpiringIn = (seconds) => `h.${btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + seconds }))}.s`

const addressOf = async (path, { host = 'itsfuze.vercel.app', token } = {}) => {
  vi.resetModules()
  vi.stubEnv('VITE_API_URL', API)
  vi.stubGlobal('location', { hostname: host })
  if (token) localStorage.setItem('user', JSON.stringify({ id: 1, token }))
  const { default: api } = await import('../../services/api')
  let sent
  await api.get(path, { adapter: async (config) => { sent = config; return { data: {}, status: 200, headers: {}, config } } })
  return { url: `${sent.baseURL}${sent.url}`, authorization: sent.headers.Authorization }
}

describe('where a request is sent', () => {
  beforeEach(() => localStorage.clear())
  afterEach(() => { vi.unstubAllGlobals(); vi.unstubAllEnvs() })

  it('sends a signed-in request through our own domain, which needs no CORS preflight', async () => {
    const token = jwtExpiringIn(600)
    expect(await addressOf('/api/bookmarks?page=2', { token })).toEqual({ url: '/api/bookmarks?page=2', authorization: `Bearer ${token}` })
  })

  // The API counts these per IP address, and through Vercel all visitors would share one.
  it.each([
    ['without a session', '/api/bookmarks', undefined],
    ['with an expired session', '/api/bookmarks', jwtExpiringIn(-5)],
    ['to sign in', '/api/auth/login', jwtExpiringIn(600)],
  ])('sends a request %s straight to the API', async (_, path, token) => {
    expect((await addressOf(path, { token })).url).toBe(`${API}${path}`)
  })

  it('uses the configured API in local development, where nothing passes requests on', async () => {
    expect((await addressOf('/api/bookmarks', { host: 'localhost', token: jwtExpiringIn(600) })).url).toBe(`${API}/api/bookmarks`)
  })
})
