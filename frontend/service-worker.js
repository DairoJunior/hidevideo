'use strict'

const CACHE_NAME = 'hidevideo-shell-v15'
const PUBLIC_ASSETS = Object.freeze([
  '/css/styles.css?v=210fb5cf69b0',
  '/js/app.js?v=15fa98aecd0c',
  '/js/audio-profiles.js?v=a23105ed5ba2',
  '/js/comparison.js?v=72f800521e77',
  '/js/execution-routing.js?v=89e15f941c2f',
  '/js/hv4-audio.js?v=ec835e8b5d1e',
  '/js/hv4.js?v=e4b24ac39638',
  '/js/language-combobox.js?v=26c5abdeabea',
  '/js/hv5.js?v=b00f6336c981',
  '/js/hv6.js?v=fc1006bbeb91',
  '/js/hv7.js?v=fcad2e84575c',
  '/js/media-result-report.js?v=a80da57048f1',
  '/js/metadata-controls.js?v=34ef12553de4',
  '/js/multipart-upload.js?v=b9604710c46d',
  '/js/upload.js?v=2d52f4a8138d',
  '/js/visual-noise.js?v=d0a1005eae83',
  '/js/websocket.js?v=6c8427f2ff8d',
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
