import { API_BASE_URL } from '../api/client'
import { REQUEST_LIMIT_MS } from '../api/requestLimits'
import i18n, { runtimeTranslationHooks, storedUiLanguage, storeTexts, SUPPORTED_LANGUAGES, type SupportedLanguage } from './index'

/**
 * KAN-209 (D-A-23, FR-A-30…32) — UI strings at runtime.
 *
 * The platform publishes a value for a key in a language through the
 * Translations panel; `GET /v1/i18n/{language}` serves what it published.
 * Resolution, per key: the published value → the shipped bundle (which stays
 * the fallback and keeps shipping) → English's (`fallbackLng`) → the loud
 * marker, which is reported to the `missing_translation` log.
 *
 * Loading (FR-A-31): the start language's map is fetched beside its bundle, and
 * main.tsx paints once both are in — or after `FIRST_PAINT_BUDGET_MS` at the
 * latest, so a slow or failing map never holds the screen longer than one
 * request should take; the published values then land as they arrive
 * (react-i18next re-renders on `added`). A switch to German, French or Italian
 * waits for that language's map with its bundle (the same budget), so the
 * switched screen shows published text at once; every switch asks again —
 * the browser revalidates by ETag, so an unchanged map costs a body-less 304
 * — and picks up a publish made meanwhile. English, the fallback, is fetched
 * at start too: its published values back every key a language lacks.
 * Never per screen.
 *
 * The map is asked for without credentials: it is the same for everyone, and
 * the sign-in page needs it before there is a session.
 *
 * Merging keeps the shipped bundle intact: each language's resources are
 * rebuilt as bundle + published values (`storeTexts` in `index.ts`, which
 * holds the bundles as fetched), so a value the platform takes back falls
 * back to the bundle text on the next load of the map.
 *
 * KAN-992: English's bundle is fetched only when it is needed; its published
 * values are fetched at start all the same and are stored on their own until
 * (if ever) the bundle arrives, so they still back a key no bundle has.
 */

export const FIRST_PAINT_BUDGET_MS = 1500
// A switch right after a fetch of that language (the bundle read's own) asks
// no second time.
const REFETCH_AFTER_MS = 2000
const MISSING_REPORT_DELAY_MS = 5000
const MISSING_REPORT_BATCH = 50
const KEY_PATH = /^[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)*$/

type PublishedValues = Record<string, string>

interface RuntimeMapBody {
  language: string
  version: number
  values: PublishedValues
}

const published = new Map<SupportedLanguage, { version: number; values: PublishedValues }>()
const appliedVersion = new Map<SupportedLanguage, number>()
const inFlight = new Map<SupportedLanguage, Promise<void>>()
const fetchedAt = new Map<SupportedLanguage, number>()
let started: Promise<void> | null = null

function isSupported(language: string): language is SupportedLanguage {
  return (SUPPORTED_LANGUAGES as readonly string[]).includes(language)
}

function withBudget(work: Promise<void>): Promise<void> {
  return Promise.race([work, new Promise<void>((resolve) => setTimeout(resolve, FIRST_PAINT_BUDGET_MS))])
}

/** Has i18next rebuild a language's texts (bundle + published values) when a
 * map newer than the one it holds has arrived. */
function apply(language: SupportedLanguage): void {
  const current = published.get(language)
  if (!current || appliedVersion.get(language) === current.version) return
  storeTexts(language)
}

/** Fetches a language's published values (one at a time per language). A
 * failure keeps whatever was published before — the bundle, at worst. */
function fetchPublished(language: SupportedLanguage): Promise<void> {
  const running = inFlight.get(language)
  if (running) return running
  const work = (async () => {
    try {
      // One that hung would keep the language's place in `inFlight` until the page is left (KAN-1719).
      const signal = AbortSignal.timeout(REQUEST_LIMIT_MS)
      const response = await fetch(`${API_BASE_URL}/i18n/${language}`, { credentials: 'omit', signal })
      if (!response.ok) return
      const body = (await response.json()) as RuntimeMapBody
      if (body && typeof body.version === 'number' && body.values && typeof body.values === 'object') {
        published.set(language, { version: body.version, values: body.values })
      }
    } catch {
      // Offline or refused: the bundle stays the answer.
    } finally {
      fetchedAt.set(language, Date.now())
      inFlight.delete(language)
    }
  })()
  const done = work.then(() => apply(language))
  inFlight.set(language, done)
  return done
}

/** The running fetch, nothing when one has just finished, else a new one. */
function fetchUnlessFresh(language: SupportedLanguage): Promise<void> {
  const running = inFlight.get(language)
  if (running) return running
  const last = fetchedAt.get(language)
  if (last !== undefined && Date.now() - last < REFETCH_AFTER_MS) return Promise.resolve()
  return fetchPublished(language)
}

function refresh(language: string): void {
  if (isSupported(language)) void fetchUnlessFresh(language)
}

// --- the missing-key report -----------------------------------------------------------------

const reported = new Set<string>()
const pending = new Map<string, Set<string>>()
let reportTimer: ReturnType<typeof setTimeout> | null = null

function queueMissing(key: string, language: string): void {
  if (!isSupported(language) || !KEY_PATH.test(key) || key.length > 255) return
  const id = `${language}\u0000${key}`
  if (reported.has(id)) return
  reported.add(id)
  if (!pending.has(language)) pending.set(language, new Set())
  pending.get(language)!.add(key)
  if (reportTimer === null) reportTimer = setTimeout(flushMissingReports, MISSING_REPORT_DELAY_MS)
}

/** Sends the keys queued since the last report — at most once per key and
 * language in a page's life, in batches the API accepts. A refused report
 * (no session yet, on the sign-in page) is dropped; the marker on screen
 * stays the loud part. Exported for tests. */
export async function flushMissingReports(): Promise<void> {
  if (reportTimer !== null) clearTimeout(reportTimer)
  reportTimer = null
  const batches: { language: string; keys: string[] }[] = []
  for (const [language, keys] of pending) {
    const all = [...keys]
    for (let i = 0; i < all.length; i += MISSING_REPORT_BATCH) {
      batches.push({ language, keys: all.slice(i, i + MISSING_REPORT_BATCH) })
    }
  }
  pending.clear()
  await Promise.all(
    batches.map((batch) =>
      fetch(`${API_BASE_URL}/i18n/missing-translations`, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(batch),
      }).catch(() => undefined),
    ),
  )
}

// --- start ----------------------------------------------------------------------------------

/**
 * Turns the runtime strings on (main.tsx, once). Resolves when the start
 * language's published values are in or the first-paint budget ran out —
 * never rejects. Later calls return the same promise.
 */
export function startRuntimeTranslations(): Promise<void> {
  if (started) return started
  runtimeTranslationHooks.beforeBundleStored = (language) => withBudget(fetchUnlessFresh(language))
  runtimeTranslationHooks.publishedValues = (language) => {
    const current = published.get(language)
    if (current) appliedVersion.set(language, current.version)
    return current?.values
  }
  runtimeTranslationHooks.onMissingKey = queueMissing
  i18n.on('languageChanged', refresh)

  // The start language's map is fetched here, beside its bundle (whose fetch
  // began when i18n initialised); English's too, bundle or not.
  const start = storedUiLanguage()
  if (start !== 'en') void fetchPublished('en')
  started = withBudget(fetchPublished(start))
  return started
}

/** After a publish in the Translations panel: this browser asks again for
 * every language it has loaded, so the editor sees the change at once
 * (everyone else sees it on their next load or switch). Nothing happens when
 * the runtime strings are off (a test that never started them). */
export async function reloadPublishedTranslations(): Promise<void> {
  if (!started) return
  const loaded = SUPPORTED_LANGUAGES.filter((language) => i18n.hasResourceBundle(language, 'translation'))
  await Promise.all(loaded.map((language) => (inFlight.get(language) ?? Promise.resolve()).then(() => fetchPublished(language))))
}

/** Test seam: forgets everything this module learnt and unhooks it. */
export function resetRuntimeTranslationsForTests(): void {
  published.clear()
  for (const language of SUPPORTED_LANGUAGES) {
    if (i18n.hasResourceBundle(language, 'translation')) storeTexts(language)
  }
  appliedVersion.clear()
  inFlight.clear()
  fetchedAt.clear()
  reported.clear()
  pending.clear()
  if (reportTimer !== null) clearTimeout(reportTimer)
  reportTimer = null
  delete runtimeTranslationHooks.beforeBundleStored
  delete runtimeTranslationHooks.publishedValues
  delete runtimeTranslationHooks.onMissingKey
  i18n.off('languageChanged', refresh)
  started = null
}
