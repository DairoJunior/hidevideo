// The kill-switch worker that replaced the legacy caching one, at the same URL
// the browser's own update check already fetches.
//
// It exists twice, and the suite runs against both: `webapp/public` is what
// Cloudflare Pages serves with the SPA, `frontend` is what FastAPI serves on
// the legacy origin, and during the cutover the edge decides which of the two
// answers `/service-worker.js` for any given browser. A copy that was left as
// a cache would re-arm the worker the other had just buried, so what has to be
// tested is that neither of them is a cache — not that one of them is not.
//
// What is worth testing is not the API calls but their ORDER, because every one
// of this file's guarantees is an ordering guarantee: claim before navigate (an
// unclaimed client cannot be navigated), unregister before navigate (which is
// what stops a second reload), and both after the caches are gone. A worker
// that made all the same calls in the wrong order would look correct and either
// fail to reload or reload forever.

const assert = require('node:assert/strict')
const fs = require('node:fs')
const test = require('node:test')
const vm = require('node:vm')

const SOURCES = ['webapp/public/service-worker.js', 'frontend/service-worker.js']

function loadWorker(source, { pages = ['https://hidevideo.pro/'], navigateFails = false } = {}) {
  const listeners = {}
  const log = []
  const clients = pages.map(url => ({
    url,
    navigate: async target => {
      log.push(`navigate:${target}`)
      if (navigateFails) throw new TypeError('not a top-level window')
      return null
    },
  }))
  const context = {
    caches: {
      keys: async () => ['hidevideo-shell-v6', 'hidevideo-shell-v9', 'unrelated'],
      delete: async name => { log.push(`delete:${name}`); return true },
    },
    self: {
      addEventListener: (name, handler) => { listeners[name] = handler },
      skipWaiting: async () => { log.push('skipWaiting') },
      registration: { unregister: async () => { log.push('unregister'); return true } },
      clients: {
        claim: async () => { log.push('claim') },
        matchAll: async options => { log.push(`matchAll:${options.type}`); return clients },
      },
    },
  }
  vm.runInNewContext(fs.readFileSync(source, 'utf8'), vm.createContext(context))
  return { listeners, log }
}

function dispatch(listener, event = {}) {
  let pending
  listener({ ...event, waitUntil: promise => { pending = promise } })
  return pending
}

for (const source of SOURCES) {
  test(`${source}: nothing is served from this worker — it registers no fetch handler`, async () => {
    const worker = loadWorker(source)
    assert.equal(worker.listeners.fetch, undefined)
  })

  test(`${source}: install does not wait for the old worker to lose its clients`, async () => {
    const worker = loadWorker(source)
    await dispatch(worker.listeners.install)
    assert.deepEqual(worker.log, ['skipWaiting'])
  })

  test(`${source}: activation deletes every cache on the origin, not only the known shells`, async () => {
    const worker = loadWorker(source)
    await dispatch(worker.listeners.activate)
    assert.deepEqual(
      worker.log.filter(entry => entry.startsWith('delete:')),
      ['delete:hidevideo-shell-v6', 'delete:hidevideo-shell-v9', 'delete:unrelated'],
    )
  })

  test(`${source}: the caches are gone, and the registration with them, before anything reloads`, async () => {
    const worker = loadWorker(source, {
      pages: ['https://hidevideo.pro/', 'https://hidevideo.pro/results'],
    })
    await dispatch(worker.listeners.activate)

    const navigations = worker.log.filter(entry => entry.startsWith('navigate:'))
    assert.deepEqual(navigations, [
      'navigate:https://hidevideo.pro/',
      'navigate:https://hidevideo.pro/results',
    ])
    // Each page is reloaded once, in place — a redirect somewhere else would
    // lose whatever the person was looking at.
    assert.equal(navigations.length, new Set(navigations).size)

    const firstNavigation = worker.log.indexOf(navigations[0])
    for (const step of ['delete:hidevideo-shell-v6', 'claim', 'unregister']) {
      assert.ok(worker.log.indexOf(step) < firstNavigation, `${step} must precede the reload`)
    }
  })

  test(`${source}: a client that refuses to be navigated does not strand the others`, async () => {
    const worker = loadWorker(source, {
      pages: ['https://hidevideo.pro/', 'https://hidevideo.pro/admin'],
      navigateFails: true,
    })
    // The demolition is finished either way: a rejected navigate leaves that
    // one tab needing a manual refresh, and nothing to retry against.
    await dispatch(worker.listeners.activate)
    assert.equal(worker.log.filter(entry => entry.startsWith('navigate:')).length, 2)
  })
}

// The legacy page must not put the worker back. It is the one page that ever
// registered one, and a `register()` left in it would reinstall the tombstone
// on every visit — a reload loop where a cache used to be.
test('the legacy page registers no service worker', () => {
  const html = fs.readFileSync('frontend/index.html', 'utf8')
  assert.ok(!/serviceWorker\s*\.\s*register/.test(html))
  assert.ok(/getRegistrations/.test(html), 'it should still undo what an earlier visit installed')
})
