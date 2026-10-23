'use strict'

const CACHE_NAME = 'hidevideo-shell-v38'
const PUBLIC_ASSETS = Object.freeze([
  '/css/styles.css?v=368b80818823',
  '/js/app.js?v=1c569bf2fc76',
  '/js/batch-manifest.js?v=dc5e82527dc0',
  '/js/hv2-robustness.js?v=44ac68abc641',
  '/js/hv2-variations.js?v=e7af98372065',
  '/js/audio-profiles.js?v=1a5812784540',
  '/js/comparison.js?v=72f800521e77',
  '/js/execution-routing.js?v=d15ba07e1d77',
  '/js/public-mode-availability.js?v=d0a440ce0a0f',
  '/js/process-request.js?v=9a1ca1415eaa',
  '/js/image-modes.js?v=393f216912fe',
  '/js/processing-estimates.js?v=227170c3d858',
  '/js/hv4.js?v=3716371942c0',
  '/js/hv5.js?v=cd71ecf70e4c',
  '/js/hv6.js?v=1d8e052d07dd',
  '/js/hv7.js?v=117783701d86',
  '/js/media-result-report.js?v=c8030231fed6',
  '/js/media-tools.js?v=ff6e4ac6885a',
  '/js/metadata-controls.js?v=dcfad3875a01',
  '/js/mode-card-details.js?v=3ddf3cadd6af',
  '/js/multipart-upload.js?v=c53cf4171cab',
  '/js/upload-validation.js?v=d7310cab03e8',
  '/js/upload.js?v=2fcb3acdab4f',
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
