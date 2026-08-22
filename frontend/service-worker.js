'use strict'

const CACHE_NAME = 'hidevideo-shell-v7'
const PUBLIC_ASSETS = Object.freeze([
  '/css/styles.css?v=20167fa265c7',
  '/js/app.js?v=1f73a67e6fb5',
  '/js/comparison.js?v=72f800521e77',
  '/js/execution-routing.js?v=9f0474c84aaf',
  '/js/hv4.js?v=05459e258e74',
  '/js/hv5.js?v=9c8fd20a6b31',
  '/js/metadata-controls.js?v=8b41cbb19bc2',
  '/js/multipart-upload.js?v=b9604710c46d',
  '/js/upload.js?v=2d52f4a8138d',
  '/js/visual-noise.js?v=d0a1005eae83',
  '/js/websocket.js?v=fe36c897b439',
])
const PUBLIC_URLS = new Set(PUBLIC_ASSETS.map(path => new URL(path, self.location.origin).href))

self.addEventListener('install', event => {
  event.waitUntil(caches.open(CACHE_NAME).then(cache => cache.addAll(PUBLIC_ASSETS)).then(() => self.skipWaiting()))
})

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys
        .filter(key => key.startsWith('hidevideo-shell-') && key !== CACHE_NAME)
        .map(key => caches.delete(key))))
      .then(() => self.clients.claim()),
  )
})

self.addEventListener('fetch', event => {
  const request = event.request
  if (request.method !== 'GET' || !PUBLIC_URLS.has(request.url)) {
    event.respondWith(fetch(request))
    return
  }
  event.respondWith(
    caches.open(CACHE_NAME).then(async cache => {
      const cached = await cache.match(request)
      if (cached) return cached
      const response = await fetch(request)
      if (response.ok && response.type !== 'opaque') await cache.put(request, response.clone())
      return response
    }),
  )
})

self.addEventListener('message', event => {
  if (event.data !== 'CLEAR_PRESENTATION_CACHE') return
  event.waitUntil(
    caches.keys().then(keys => Promise.all(
      keys.filter(key => key.startsWith('hidevideo-shell-')).map(key => caches.delete(key)),
    )),
  )
})
