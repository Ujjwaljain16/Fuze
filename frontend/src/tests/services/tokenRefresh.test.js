import { describe, it, expect, vi, beforeEach } from 'vitest'
import axios from 'axios'
import api, { refreshTokenIfNeeded } from '../../services/api'

const jwtExpiringIn = (seconds) => {
  const payload = btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + seconds }))
  return `header.${payload}.signature`
}

describe('token refresh', () => {
  beforeEach(() => {
    localStorage.clear()
    vi.restoreAllMocks()
  })

  it('does not refresh while the access token is still valid', async () => {
    localStorage.setItem('user', JSON.stringify({ id: 1, token: jwtExpiringIn(3600), refresh_token: 'r1' }))
    const post = vi.spyOn(axios, 'post')
    await refreshTokenIfNeeded()
    expect(post).not.toHaveBeenCalled()
  })

  it('sends the refresh token (not the access token) and stores the rotated pair', async () => {
    localStorage.setItem('user', JSON.stringify({ id: 1, token: jwtExpiringIn(30), refresh_token: 'r1' }))
    const post = vi.spyOn(axios, 'post').mockResolvedValue({ data: { access_token: 'a2', refresh_token: 'r2' } })

    await refreshTokenIfNeeded()

    expect(post).toHaveBeenCalledTimes(1)
    expect(post.mock.calls[0][0]).toMatch(/\/api\/auth\/refresh$/)
    expect(post.mock.calls[0][2].headers).toEqual({ Authorization: 'Bearer r1' })
    // Credentialed, it is blocked at the CORS preflight on Hugging Face and never sent.
    expect(post.mock.calls[0][2].withCredentials).toBe(false)
    const stored = JSON.parse(localStorage.getItem('user'))
    expect(stored).toMatchObject({ id: 1, token: 'a2', access_token: 'a2', refresh_token: 'r2' })
  })

  it('falls back to the cookie when a session has no stored refresh token', async () => {
    localStorage.setItem('user', JSON.stringify({ id: 1, token: jwtExpiringIn(0) }))
    const post = vi.spyOn(axios, 'post').mockResolvedValue({ data: { access_token: 'a2', refresh_token: 'r2' } })
    await refreshTokenIfNeeded()
    expect(post.mock.calls[0][2]).toMatchObject({ withCredentials: true, headers: {} })
  })

  it('refreshes once for requests that fail together, and sends each again with the new token', async () => {
    localStorage.setItem('user', JSON.stringify({ id: 1, token: 'old', refresh_token: 'r1' }))
    let answerRefresh
    const post = vi.spyOn(axios, 'post').mockReturnValue(new Promise((resolve) => { answerRefresh = resolve }))
    const sent = []
    const adapter = (config) => {
      const token = config.headers.Authorization
      sent.push(`${config.url} ${token}`)
      if (token === 'Bearer a2') return Promise.resolve({ status: 200, data: `answer to ${config.url}`, headers: {}, config })
      return Promise.reject(new axios.AxiosError('expired', 'ERR_BAD_REQUEST', config, {}, { status: 401, data: {}, headers: {}, config }))
    }

    const requests = [api.get('/api/projects', { adapter }), api.get('/api/bookmarks', { adapter })]
    await vi.waitFor(() => expect(post).toHaveBeenCalled())
    await new Promise((resolve) => setTimeout(resolve)) // both 401s are in before the refresh answers
    answerRefresh({ data: { access_token: 'a2', refresh_token: 'r2' } })

    const answers = await Promise.all(requests)
    expect(answers.map((r) => r.data)).toEqual(['answer to /api/projects', 'answer to /api/bookmarks'])
    // A refresh token works once: a second refresh with it would end the session.
    expect(post).toHaveBeenCalledTimes(1)
    expect(sent.sort()).toEqual([
      '/api/bookmarks Bearer a2', '/api/bookmarks Bearer old', '/api/projects Bearer a2', '/api/projects Bearer old',
    ])
    expect(JSON.parse(localStorage.getItem('user'))).toMatchObject({ token: 'a2', refresh_token: 'r2' })
  })

  it('does not send a request a third time when the new token is refused too', async () => {
    localStorage.setItem('user', JSON.stringify({ id: 1, token: 'old', refresh_token: 'r1' }))
    const post = vi.spyOn(axios, 'post').mockResolvedValue({ data: { access_token: 'a2', refresh_token: 'r2' } })
    const adapter = vi.fn((config) => Promise.reject(
      new axios.AxiosError('expired', 'ERR_BAD_REQUEST', config, {}, { status: 401, data: {}, headers: {}, config })))
    await expect(api.get('/api/projects', { adapter })).rejects.toMatchObject({ response: { status: 401 } })
    expect(adapter).toHaveBeenCalledTimes(2)
    expect(post).toHaveBeenCalledTimes(1)
  })

  describe('when a request comes back 401 and the refresh fails', () => {
    const fail = (status) => Promise.reject(Object.assign(new Error('failed'), status ? { response: { status } } : {}))
    let expired

    const run = async (refreshStatus) => {
      expired = vi.fn()
      window.addEventListener('authExpired', expired)
      localStorage.setItem('user', JSON.stringify({ id: 1, token: 'old', refresh_token: 'r1' }))
      vi.spyOn(axios, 'post').mockImplementation(() => fail(refreshStatus))
      const adapter = (config) => Promise.reject(
        new axios.AxiosError('expired', 'ERR_BAD_REQUEST', config, {}, { status: 401, data: {}, headers: {}, config }))
      const error = await api.get('/api/projects', { adapter }).catch((e) => e)
      window.removeEventListener('authExpired', expired)
      return error
    }

    it.each([[503], [429], [undefined]])('keeps the session when the refresh answers %s', async (status) => {
      const error = await run(status)
      expect(JSON.parse(localStorage.getItem('user'))).toMatchObject({ refresh_token: 'r1' })
      expect(expired).not.toHaveBeenCalled()
      expect(error.response?.status).toBe(status)
    })

    it.each([[401], [403], [422]])('ends the session when the refresh token is rejected with %s', async (status) => {
      await run(status)
      expect(localStorage.getItem('user')).toBeNull()
      expect(expired).toHaveBeenCalledTimes(1)
    })
  })
})
