// KAN-1777 — makes the trial page open without reception: its own service worker and a cache of the
// page and every built file it has loaded. Removed with the trial.
const WORKER = '/handover-trial-sw.js'
const PAGE = '/handover-trial'
const CACHE = 'handover-trial'

const builtFiles = (html: string) => [...html.matchAll(/(?:src|href)="(\/assets\/[^"]+)"/g)].map(([, path]) => path)

function loadedFiles(): string[] {
  return performance
    .getEntriesByType('resource')
    .map((entry) => new URL(entry.name, location.href))
    .filter((url) => url.origin === location.origin && url.pathname.startsWith('/assets/'))
    .map((url) => url.pathname)
}

async function activated(registration: ServiceWorkerRegistration): Promise<void> {
  const worker = registration.installing ?? registration.waiting
  if (!worker) return
  await new Promise<void>((resolve) => {
    const check = () => {
      if (worker.state === 'activated' || worker.state === 'redundant') resolve()
    }
    worker.addEventListener('statechange', check)
    check()
  })
}

/** True once the page would open without reception: the worker runs, and the kept page and every
 * file this build loaded are in the cache. False in a browser that cannot, in the development
 * server (no built files) and when the server already holds a newer build than the one on screen. */
export async function keepPageForOffline(): Promise<boolean> {
  if (!('serviceWorker' in navigator) || !('caches' in window)) return false
  const registration = await navigator.serviceWorker.register(WORKER, { scope: PAGE })
  await activated(registration)
  if (!registration.active) return false

  const cache = await caches.open(CACHE)
  const answer = await fetch(PAGE, { cache: 'no-store' }).catch(() => null)
  // Without reception the kept page is what is on screen: is all of it still there?
  const page = answer?.ok ? answer : await cache.match(PAGE)
  if (!page) return false
  const named = builtFiles(await page.clone().text())
  const onScreen = new Set(builtFiles(document.head.innerHTML))
  if (named.length === 0 || !named.every((path) => onScreen.has(path))) return false

  const files = [...new Set([...named, ...loadedFiles()])]
  const kept = await Promise.all(files.map((path) => cache.match(path, { ignoreVary: true })))
  // The files first, the page naming them last: never a kept page without its files.
  await cache.addAll(files.filter((_, index) => !kept[index]))
  await cache.put(PAGE, page)
  return true
}

/** Takes the worker and the cache off this phone; the push worker (scope `/`) stays. */
export async function forgetOfflinePage(): Promise<void> {
  if ('caches' in window) await caches.delete(CACHE)
  if (!('serviceWorker' in navigator)) return
  const registrations = await navigator.serviceWorker.getRegistrations()
  const own = registrations.filter(({ scope }) => scope === new URL(PAGE, location.href).href)
  await Promise.all(own.map((registration) => registration.unregister()))
}
