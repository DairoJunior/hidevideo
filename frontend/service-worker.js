'use strict'

const CACHE_NAME = 'hidevideo-shell-v31'
const PUBLIC_ASSETS = Object.freeze([
  '/css/styles.css?v=30c4f7e5a1f5',
  '/js/app.js?v=a94bd376b91f',
  '/js/hv2-robustness.js?v=250dd53b6e91',
  '/js/hv2-variations.js?v=e7af98372065',
  '/js/audio-profiles.js?v=a23105ed5ba2',
  '/js/comparison.js?v=72f800521e77',
  '/js/execution-routing.js?v=d15ba07e1d77',
  '/js/process-request.js?v=8ab0e6d0141c',
  '/js/hv4.js?v=3716371942c0',
  '/js/hv5.js?v=b00f6336c981',
  '/js/hv6.js?v=d5c1d3e997ef',
  '/js/hv7.js?v=b876da8b3aa4',
  '/js/media-result-report.js?v=fe756368c016',
  '/js/media-tools.js?v=ff6e4ac6885a',
  '/js/metadata-controls.js?v=dcfad3875a01',
  '/js/mode-card-details.js?v=3ddf3cadd6af',
  '/js/multipart-upload.js?v=c53cf4171cab',
  '/js/upload-validation.js?v=238a63295e19',
  '/js/upload.js?v=d041ce1e87de',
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
