/** Runs public/sw.js itself, with a fake cache and network, and sends it the events a browser would. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import fs from 'node:fs'
import path from 'node:path'
import vm from 'node:vm'

const SOURCE = fs.readFileSync(path.resolve(__dirname, '..', '..', 'public', 'sw.js'), 'utf8')
const ORIGIN = 'https://fuze.test'
const keyOf = (request) => {
  const { pathname, search } = new URL(request.url || request, ORIGIN)
  return pathname + search
}

/** A response as the browser gives it for a file of the same site. */
const file = (body, type, status = 200) => {
  const response = new Response(body, { status, headers: { 'content-type': type } })
  Object.defineProperty(response, 'type', { value: 'basic' })
  response.clone = () => file(body, type, status)
  return response
}
const html = (body, status) => file(body, 'text/html; charset=utf-8', status)

let stores // cache name -> Map of address -> response
let listeners
let network // what the network answers for an address
let self

const startWorker = () => {
  stores = new Map()
  listeners = {}
  network = vi.fn()
  const fetch = async (request) => network(keyOf(request))
  const open = (name) => {
    if (!stores.has(name)) stores.set(name, new Map())
    const store = stores.get(name)
    return {
      add: async (url) => { store.set(keyOf(url), await fetch(url)) },
      put: async (request, response) => { store.set(keyOf(request), response) },
      keys: async () => [...store.keys()],
      delete: async (key) => store.delete(key),
    }
  }
  self = {
    location: { origin: ORIGIN },
    addEventListener: (type, listener) => { listeners[type] = listener },
    skipWaiting: vi.fn(),
    clients: { claim: vi.fn() },
  }
  const caches = {
    open: async (name) => open(name),
    keys: async () => [...stores.keys()],
    delete: async (name) => stores.delete(name),
    match: async (request, { cacheName }) => stores.get(cacheName)?.get(keyOf(request)),
  }
  vm.runInNewContext(SOURCE, { self, caches, fetch, URL, Response, Promise, console })
}

const lifecycle = async (type) => {
  let done
  listeners[type]({ waitUntil: (promise) => { done = promise } })
  await done
}

/** What the page gets, or 'browser' when the worker leaves the request alone. */
const ask = async (address, { mode = 'no-cors' } = {}) => {
  let answer = 'browser'
  listeners.fetch({
    request: { url: new URL(address, ORIGIN).href, mode },
    respondWith: (promise) => { answer = promise },
  })
  return answer
}
const visit = (address) => ask(address, { mode: 'navigate' })
const offline = () => network.mockRejectedValue(new TypeError('Failed to fetch'))
const cached = () => [...stores.values()].flatMap((store) => [...store.keys()])

describe('service worker', () => {
  beforeEach(startWorker)

  it('takes over at once, keeping only this version of the caches', async () => {
    stores.set('shell-old', new Map())
    stores.set('assets-old', new Map())
    network.mockImplementation(async () => html('shell'))
    await lifecycle('install')
    await lifecycle('activate')
    expect([...stores.keys()]).toEqual(['shell-__BUILD_HASH__'])
    expect(cached()).toEqual(['/index.html', '/manifest.json'])
    expect(self.skipWaiting).toHaveBeenCalled()
    expect(self.clients.claim).toHaveBeenCalled()
  })

  it('installs although a file could not be fetched', async () => {
    offline()
    await lifecycle('install')
    expect(self.skipWaiting).toHaveBeenCalled()
  })

  it('shows the newest page while online, and the last one seen while offline', async () => {
    network.mockResolvedValueOnce(html('version 1'))
    expect(await (await visit('/dashboard')).text()).toBe('version 1')
    network.mockResolvedValueOnce(html('version 2'))
    expect(await (await visit('/bookmarks')).text()).toBe('version 2')
    expect(network).toHaveBeenLastCalledWith('/bookmarks')
    offline()
    expect(await (await visit('/projects/7')).text()).toBe('version 2')
  })

  it('does not keep an error page for later', async () => {
    network.mockResolvedValueOnce(html('good'))
    await visit('/')
    network.mockResolvedValueOnce(html('server error', 500))
    expect((await visit('/')).status).toBe(500)
    offline()
    expect(await (await visit('/')).text()).toBe('good')
  })

  it('says it is offline when nothing was kept yet', async () => {
    offline()
    const response = await visit('/dashboard')
    expect(response.status).toBe(503)
    expect(await response.text()).toMatch(/Offline/)
  })

  it('opens a shared link without storing its address', async () => {
    network.mockResolvedValueOnce(html('app'))
    expect(await (await visit('/share?url=https%3A%2F%2Fprivate.example')).text()).toBe('app')
    expect(cached()).toEqual(['/index.html'])
  })

  it.each(['/login?redirect=%2Fshare', '/oauth/callback'])('always asks the network for %s and keeps nothing', async (address) => {
    network.mockResolvedValueOnce(html('sign in'))
    expect(await (await visit(address)).text()).toBe('sign in')
    expect(cached()).toEqual([])
  })

  it('leaves API calls and other sites to the browser', async () => {
    expect(await ask('/api/bookmarks')).toBe('browser')
    expect(await ask('https://api.example.com/logo.png')).toBe('browser')
    expect(network).not.toHaveBeenCalled()
  })

  it('fetches a code file once', async () => {
    network.mockResolvedValueOnce(file('code', 'text/javascript'))
    expect(await (await ask('/assets/js/index-abc.js')).text()).toBe('code')
    offline()
    expect(await (await ask('/assets/js/index-abc.js')).text()).toBe('code')
  })

  it.each(['/assets/js/gone.js', '/assets/css/gone.css', '/assets/gone.json'])('never keeps a page that came back in place of %s', async (address) => {
    network.mockResolvedValueOnce(html('<!doctype html>'))
    await ask(address)
    expect(cached()).toEqual([])
  })

  it('drops the oldest files when it holds too many', async () => {
    network.mockImplementation(async () => file('code', 'text/javascript'))
    for (let i = 1; i <= 121; i++) await ask(`/assets/js/${i}.js`)
    expect(cached()).toHaveLength(120)
    expect(cached()).not.toContain('/assets/js/1.js')
  })
})
