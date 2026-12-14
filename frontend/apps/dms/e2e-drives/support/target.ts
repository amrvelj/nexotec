// KAN-1010 (AS2-13) criterion 1: a test drive runs against staging or against a local server,
// and nowhere else. The test Betrieb's three users exist only on staging and in a local run of
// scripts/seed_test_betrieb.py; a drive types a password into whatever page it is pointed at, so
// the address is checked before the browser opens - the same rule as scripts/dev/staging-session
// (ADR-310): staging's own origin, or a loopback address, as a bare origin.

/** Staging's origin: the SPA and the API are served from it (render.yaml, `dms-staging`). */
export const STAGING_ORIGIN = 'https://dms-staging-tb9w.onrender.com'

/** A local run: the Vite dev server of `npm run dev`, talking to `scripts/dev/run-api` on :8000. */
export const LOCAL_DEFAULT = 'http://localhost:5173'

const LOOPBACK_HOSTS = new Set(['localhost', '127.0.0.1', '[::1]'])

export type Target = { origin: string; kind: 'staging' | 'local' }

/** The drive's target for `DRIVE_BASE_URL` (unset: the local dev server), or an Error saying why
 * this address is refused. Pure, so the rule is tested without a browser. */
export function resolveTarget(raw: string | undefined): Target | Error {
  const value = (raw ?? '').trim() || LOCAL_DEFAULT
  let url: URL
  try {
    url = new URL(value)
  } catch {
    return refusal(value)
  }
  // An origin is all it may name: a path, query, fragment or user would let a look-alike through.
  const bare =
    (url.pathname === '/' || url.pathname === '') &&
    url.search === '' &&
    url.hash === '' &&
    url.username === '' &&
    url.password === '' &&
    !value.includes('@')
  if (!bare) return refusal(value)
  if (url.origin === STAGING_ORIGIN) return { origin: url.origin, kind: 'staging' }
  if ((url.protocol === 'http:' || url.protocol === 'https:') && LOOPBACK_HOSTS.has(url.hostname)) {
    return { origin: url.origin, kind: 'local' }
  }
  return refusal(value)
}

function refusal(value: string): Error {
  return new Error(
    `${shown(value)} is not staging (${STAGING_ORIGIN}) or a local address, as a bare origin: ` +
      'the test Betrieb exists nowhere else, and a drive signs in nowhere else.',
  )
}

/** The refused address as a message may show it: scheme, host and path only. A user part, a query or
 * a fragment may hold a credential, and a refusal ends up in a console or a CI log. */
export function shown(value: string): string {
  try {
    const url = new URL(value)
    return `${url.protocol}//${url.host}${url.pathname === '/' ? '' : url.pathname}`
  } catch {
    return 'The address given'
  }
}

/** Whether a request may leave the browser: the target's own origin, and on a local run the
 * local API (any loopback origin). support/drive.ts applies it to every request and WebSocket of the
 * drive's browser context (popups included), and fails the drive on a redirect hop it could not stop. */
export function mayNavigate(target: Target, requestUrl: string): boolean {
  let url: URL
  try {
    url = new URL(requestUrl)
  } catch {
    return false
  }
  if (url.protocol === 'about:' || url.protocol === 'data:' || url.protocol === 'blob:') return true
  if (url.origin === target.origin) return true
  return target.kind === 'local' && LOOPBACK_HOSTS.has(url.hostname)
}
