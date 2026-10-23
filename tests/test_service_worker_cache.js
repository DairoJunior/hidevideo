const assert = require('node:assert/strict')
const fs = require('node:fs')
const test = require('node:test')
const vm = require('node:vm')

function loadWorker() {
  const listeners = {}
  const opened = []
  const deleted = []
  const network = []
  const cacheHits = new Map()
  const cache = {
    addAll: async urls => opened.push(...urls),
    match: async request => cacheHits.get(request.url),
    put: async () => undefined,
  }
  const context = {
    URL,
    Request,
    Response,
    fetch: async request => {
      network.push(typeof request === 'string' ? request : request.url)
      return new Response('network', { status: 200 })
    },
    caches: {
      open: async () => cache,
      keys: async () => ['hidevideo-shell-old', 'unrelated'],
      delete: async key => { deleted.push(key); return true },
    },
    self: {
      location: { origin: 'https://hidevideo.pro' },
      addEventListener: (name, handler) => { listeners[name] = handler },
      skipWaiting: async () => undefined,
      clients: { claim: async () => undefined },
    },
  }
  vm.runInNewContext(
    fs.readFileSync('frontend/service-worker.js', 'utf8'),
    vm.createContext(context),
  )
  return { listeners, opened, deleted, network, cacheHits }
}

test('release cache version and current application assets are current', () => {
  const source = fs.readFileSync('frontend/service-worker.js', 'utf8')
  assert.match(source, /hidevideo-shell-v38/)
  assert.match(source, /\/js\/batch-manifest\.js\?v=[a-f0-9]{12}/)
  assert.match(source, /\/js\/processing-estimates\.js\?v=[a-f0-9]{12}/)
  assert.match(source, /\/js\/public-mode-availability\.js\?v=[a-f0-9]{12}/)
})

function dispatch(listener, event) {
  let pending
  listener({ ...event, waitUntil: promise => { pending = promise } })
  return pending
}

test('install precaches only versioned public application assets', async () => {
  const worker = loadWorker()
  await dispatch(worker.listeners.install, {})
  assert.ok(worker.opened.length > 0)
  for (const url of worker.opened) {
    assert.match(url, /^\/(?:css|js)\/.+\?v=[a-f0-9]{12}$/)
    assert.doesNotMatch(url, /^\/(?:api|login|admin|desktop|upload|download)(?:\/|\?|$)/i)
  }
})

test('API and signed R2 requests always bypass Cache Storage', async () => {
  const worker = loadWorker()
  for (const url of [
    'https://hidevideo.pro/api/uploads',
    'https://example.r2.cloudflarestorage.com/object?X-Amz-Signature=secret',
  ]) {
    let responsePromise
    worker.listeners.fetch({
      request: new Request(url),
      respondWith: promise => { responsePromise = promise },
    })
    assert.equal((await responsePromise).status, 200)
  }
  assert.equal(worker.network.length, 2)
})

test('activation deletes only obsolete HideVideo shell caches', async () => {
  const worker = loadWorker()
  await dispatch(worker.listeners.activate, {})
  assert.deepEqual(worker.deleted, ['hidevideo-shell-old'])
})
