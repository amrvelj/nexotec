// KAN-1777 — the handover trial's own service worker: opens `/handover-trial` without reception, and
// nothing else (its scope is that one address; `sw.js` is push only). The page fills the cache
// (`handoverTrial/offline.ts`). Removed with the trial.
const CACHE = 'handover-trial'
const PAGE = '/handover-trial'

self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()))

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url)
  if (event.request.method !== 'GET' || url.origin !== self.location.origin) return
  if (event.request.mode === 'navigate') event.respondWith(page())
  else if (url.pathname.startsWith('/assets/')) event.respondWith(asset(event.request))
})

/** The server's page; the kept one when there is no answer within three seconds, or no good one. */
async function page() {
  const cache = await caches.open(CACHE)
  const kept = await cache.match(PAGE)
  if (!kept) return fetch(PAGE)
  try {
    const response = await fetch(PAGE, { signal: AbortSignal.timeout(3000) })
    return response.ok ? response : kept
  } catch {
    return kept
  }
}

/** Built files carry their content's hash in their name, so a kept one is never out of date. */
async function asset(request) {
  const cache = await caches.open(CACHE)
  return (await cache.match(request, { ignoreVary: true })) ?? fetch(request)
}
