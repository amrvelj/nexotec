import { createInstance, type ResourceKey, type TFunction } from 'i18next'
import { initReactI18next } from 'react-i18next'
// The one formatter by its own module, not the kit's barrel: the shared test
// setup imports this file to wait for the start language (KAN-438), and the
// barrel would load the kit's dependencies before a test file can mock them.
import { formatNumber } from '@nexotec/ui-kit/src/format/swissNumber'
import { readLocalMirror, UI_PREFERENCES_STORAGE_KEY } from '../hooks/persistedPreferenceStorage'
import type { TextPart } from './textParts'

export const SUPPORTED_LANGUAGES = ['de', 'fr', 'it', 'en'] as const
export type SupportedLanguage = (typeof SUPPORTED_LANGUAGES)[number]

const FALLBACK_LANGUAGE: SupportedLanguage = 'en'

// The app's own instance, not the library's shared one: `changeLanguage` is
// replaced below, and that stays inside this module.
const i18next = createInstance()

function isSupported(language: string): language is SupportedLanguage {
  return (SUPPORTED_LANGUAGES as readonly string[]).includes(language)
}

// KAN-438, KAN-992 (ADR-293, ADR-305): no language ships with the app, and a
// language is not one file but a few: its texts are split into parts (textParts.json).
// `core` holds what the start-up code uses (the shell, sign-in, shared
// components, the refusal texts) and is the only part fetched before the first
// paint — the user's start language's (`storedUiLanguage`, German for a new
// browser; main.tsx paints only once `i18nReady` resolves, so nobody sees
// another language or a key first). Each other part is fetched when a screen
// that needs it opens, before that screen paints (`needTexts`, called by
// `lazyPage`), and from then on with every language switched to.
// `changeLanguage` waits for every part asked for so far before it switches, so
// a switch never shows keys or a half-translated screen.
//
// English is the fallback and is fetched only when it is needed: when it is
// the user's language, when a part of a language cannot be fetched, and when a
// key turns out to be missing from the active language (see
// `parseMissingKeyHandler` below) — then only the part that holds the key.
// `localeKeyParity.test.ts` keeps the four languages on the same keys, so the
// last case is a key no bundle has, or a plural form the active language needs
// and lacks: French and Italian have no `_many` form, which their plural rules
// ask for at exact millions, and English's `_other` then answers (KAN-1025).
// Until English is in, such a key shows the missing-key marker; Anto accepted
// that on 2026-12-06 (ADR-293).
//
// A part that cannot be fetched (offline, a file removed by a deploy) is asked
// for twice more (350 ms, then 700 ms); if that fails too, English's part is
// fetched the same way and those texts show in English, as a key missing from
// the active language always does. The next screen that names the part, or
// the next switch, asks for it again (a screen already shown keeps English). When
// English cannot be fetched either, a switch does not happen (the screen keeps
// the language it has), a start shows the missing-key marker, and a screen
// shows the reload screen (`needTexts` answers false; `lazyPage` throws).
//
// How a part is fetched is not this module's to know: the entry hands the
// fetches in (`fetchTextsWith`, from the generated `bundleLoaders.ts`). A
// module names the files it imports by their hashed names, and this one is
// start-up code that most files import (`shared`, chunkGroups.ts): held here,
// one changed text renamed 121 of 186 built files. The entry is renamed with
// any screen anyway, and nothing imports it.
type Fetch = () => Promise<{ default: ResourceKey }>
export type TextSource = {
  /** One fetch per language and part. */
  loaders: Record<SupportedLanguage, Record<TextPart, Fetch>>
  /** The part that holds each top-level namespace. */
  partOf: Record<string, TextPart>
}
let source: TextSource | undefined

const CORE: TextPart = 'core'

/** KAN-209 — the seams the runtime UI strings (`runtimeTranslations.ts`) plug
 * into; all stay unset unless `startRuntimeTranslations()` ran (main.tsx
 * does; a test opts in), so a test that never asks for them sees the bundles
 * alone and reaches no network.
 *
 * - `beforeBundleStored` is called once per language, when its first part is
 *   fetched, and every part of it waits for that call before i18next gets
 *   it, so a switch to that language shows the published text at once, never
 *   the bundle text first. It never rejects: a runtime
 *   map that cannot be fetched leaves the bundle as it is.
 * - `publishedValues` answers the platform's published values for a language
 *   (dotted key path → text); `storeTexts` writes them over the bundle.
 * - `onMissingKey` hears every key that resolved in neither the active
 *   language nor the fallback, the moment it renders as the marker. */
export const runtimeTranslationHooks: {
  beforeBundleStored?: (language: SupportedLanguage) => Promise<void>
  publishedValues?: (language: SupportedLanguage) => Record<string, string> | undefined
  onMissingKey?: (key: string, language: string) => void
} = {}

// A failed fetch is asked for again after these waits, then given up.
const RETRY_AFTER_MS = [350, 700]

// The parts asked for so far: `core` from the start, the others as screens
// need them. Every language switched to fetches all of them.
const wanted = new Set<TextPart>([CORE])

// Each language's parts as fetched. Never changed: what i18next holds is
// rebuilt from them (`storeTexts`), so a published value the platform takes
// back falls back to the bundle text.
const fetched = new Map<SupportedLanguage, Map<TextPart, ResourceKey>>()
const fetching = new Map<string, Promise<boolean>>()

function textSource(): TextSource {
  if (!source) throw new Error('i18n: fetchTextsWith() has not been called yet (main.tsx does, and the test setup)')
  return source
}

function has(language: SupportedLanguage, part: TextPart): boolean {
  return fetched.get(language)?.has(part) ?? false
}

async function fetchPart(language: SupportedLanguage, part: TextPart): Promise<ResourceKey | null> {
  const fetchIt = textSource().loaders[language][part]
  for (let attempt = 0; ; attempt += 1) {
    try {
      return (await fetchIt()).default
    } catch {
      if (attempt === RETRY_AFTER_MS.length) return null
      await new Promise((resolve) => setTimeout(resolve, RETRY_AFTER_MS[attempt]))
    }
  }
}

/** A copy of the bundle with the published values written over it (dotted paths). */
function withPublishedValues(bundle: ResourceKey, values: Record<string, string>): ResourceKey {
  const merged = JSON.parse(JSON.stringify(bundle)) as Record<string, unknown>
  for (const [path, value] of Object.entries(values)) {
    const segments = path.split('.')
    let node = merged
    for (const segment of segments.slice(0, -1)) {
      const next = node[segment]
      if (next === null || typeof next !== 'object') node[segment] = {}
      node = node[segment] as Record<string, unknown>
    }
    node[segments[segments.length - 1]] = value
  }
  return merged as ResourceKey
}

/** Gives i18next a language's texts: the parts fetched so far (each holds
 * whole top-level namespaces, so they are put side by side) with the
 * platform's published values over them (KAN-209). A language with no part in
 * holds nothing — except English, the fallback, which then holds its
 * published values alone: they back every key no bundle has, also for a user
 * who never fetched English. Called when a part arrives and by
 * `runtimeTranslations.ts` when a newer map did. */
export function storeTexts(language: SupportedLanguage): void {
  const parts = fetched.get(language)
  const values = runtimeTranslationHooks.publishedValues?.(language) ?? {}
  // Removed first, so that a published key no bundle has goes when the
  // platform takes it back; nothing renders between the two calls.
  if (i18next.hasResourceBundle(language, 'translation')) i18next.removeResourceBundle(language, 'translation')
  if (!parts && (language !== FALLBACK_LANGUAGE || Object.keys(values).length === 0)) return
  const bundle = Object.assign({}, ...(parts ? [...parts.values()] : [])) as ResourceKey
  i18next.addResourceBundle(language, 'translation', withPublishedValues(bundle, values))
}

/** Resolves `true` once the part is in i18next, `false` when it could not be
 * fetched (asked for again by the next call). One fetch at a time per
 * language and part. */
function partIn(language: SupportedLanguage, part: TextPart): Promise<boolean> {
  if (has(language, part)) return Promise.resolve(true)
  const key = `${language}/${part}`
  let running = fetching.get(key)
  if (!running) {
    running = fetchPart(language, part)
      .then(async (texts) => {
        if (texts === null) return false
        await publishedValuesFetched(language)
        const parts = fetched.get(language) ?? new Map<TextPart, ResourceKey>()
        parts.set(part, texts)
        fetched.set(language, parts)
        storeTexts(language)
        return true
      })
      .finally(() => fetching.delete(key))
    fetching.set(key, running)
  }
  return running
}

// KAN-209: the published values are fetched (`beforeBundleStored`) once per
// language, when its first part arrives, and every part of that language
// waits for that one fetch: a later part stores them as they are, so it never
// waits for another round trip (runtimeTranslations.ts refreshes the map on a
// switch and on its own schedule).
const publishedFetch = new Map<SupportedLanguage, { hook: unknown; done: Promise<void> }>()
function publishedValuesFetched(language: SupportedLanguage): Promise<void> {
  const hook = runtimeTranslationHooks.beforeBundleStored
  if (!hook) return Promise.resolve()
  const known = publishedFetch.get(language)
  if (known && known.hook === hook) return known.done
  const done = hook(language)
  publishedFetch.set(language, { hook, done })
  return done
}

async function partsIn(language: SupportedLanguage, parts: Iterable<TextPart>): Promise<boolean> {
  return (await Promise.all([...parts].map((part) => partIn(language, part)))).every(Boolean)
}

/** The language's own texts of these parts, or, for those that cannot be
 * fetched, English's. `false`: some of them cannot be shown in any language. */
async function textsIn(language: SupportedLanguage, parts: Iterable<TextPart> = wanted): Promise<boolean> {
  const list = [...parts]
  if (await partsIn(language, list)) return true
  if (language === FALLBACK_LANGUAGE) return false
  return partsIn(
    FALLBACK_LANGUAGE,
    list.filter((part) => !has(language, part)),
  )
}

/** Fetches English now, every part asked for so far (the shared test setup,
 * whose tests read English texts directly; the app fetches it only when it is
 * needed). */
export function loadFallbackTexts(): Promise<boolean> {
  return partsIn(FALLBACK_LANGUAGE, wanted)
}

/** Fetches the parts a screen needs — all of them when it names none — in the
 * language on screen (and in the one being switched to), and resolves once
 * they are in: `lazyPage` waits for it before the screen paints, so a screen
 * never shows a key or another language first. `false`: they could not be
 * fetched in the language or in English (the screen shows the reload screen). */
export async function needTexts(parts?: readonly TextPart[]): Promise<boolean> {
  const list = parts ?? (Object.keys(textSource().loaders[FALLBACK_LANGUAGE]) as TextPart[])
  for (const part of list) wanted.add(part)
  const current = isSupported(i18next.language) ? i18next.language : storedUiLanguage()
  // A switch still waiting for its texts fetched the parts wanted when it
  // began; this one joins it, so the switch never lands without it.
  const switching = switchingTo !== undefined && switchingTo !== current ? switchingTo : undefined
  const [shown] = await Promise.all([textsIn(current, list), ...(switching ? [textsIn(switching, list)] : [])])
  return shown
}

/** The part that holds a key (its top-level namespace's), if the key has one. */
function partOfKey(key: string): TextPart | undefined {
  return source?.partOf[key.split('.')[0]]
}

// WP-6c PR-12: "a missing key renders a loud marker and never a German
// fallback" — fallbackLng still covers the narrower case this app has
// always guarded against (a key present in the active language's bundle
// simply not existing, falling through to English rather than silently
// rendering German). parseMissingKeyHandler covers the wider one: a key
// absent from EVERY bundle, active and fallback alike, which i18next's own
// default behaviour renders as the bare key path — legible enough to spot
// in a code review, but not the deliberate, impossible-to-mistake-for-
// content marker this app wants a tester or a screen-reader user to see.
/** The `ui` preference mirror's language — the user's last choice in this
 * browser, or the server's answer it last mirrored (since KAN-104 item 2, a
 * new user's starting language, the home Betrieb's) — the shell's first
 * frame, else German. The server's preference still wins once it arrives
 * (DmsShell switches to it). */
export function storedUiLanguage(): SupportedLanguage {
  const { uiLanguage } = readLocalMirror<{ uiLanguage?: unknown }>(UI_PREFERENCES_STORAGE_KEY, {})
  return (SUPPORTED_LANGUAGES as readonly unknown[]).includes(uiLanguage) ? (uiLanguage as SupportedLanguage) : 'de'
}

const initialised = i18next.use(initReactI18next).init({
  // No texts yet and no i18next backend: the bundles are fetched and stored
  // by this file (`partIn`), English only when it is needed.
  resources: {},
  // i18next takes the start language while `init` runs, before
  // `changeLanguage` below is replaced by the one that waits for the texts.
  initAsync: false,
  lng: storedUiLanguage(),
  fallbackLng: FALLBACK_LANGUAGE,
  interpolation: { escapeValue: false },
  // KAN-209: a key in neither the platform's published values nor any
  // bundle is reported (FR-A-30) — never rendered blank, never German.
  // KAN-992: a key whose part is not in the active language yet belongs to
  // a screen that did not name that part in App.tsx (chunk-groups.test.ts
  // holds that every screen names what it uses), or its part is still on its
  // way: the part is fetched (once), nothing reported. A key the active
  // language's part lacks may still have an English text: English's part is
  // fetched (once), nothing reported yet. Each arrival re-renders every
  // translated component (`bindI18nStore`), and the key then shows its text,
  // or this marker again and is reported.
  parseMissingKeyHandler: (key) => {
    const part = partOfKey(key)
    const active = isSupported(i18next.language) ? i18next.language : FALLBACK_LANGUAGE
    if (part !== undefined && !has(active, part) && !has(FALLBACK_LANGUAGE, part)) void needTexts([part])
    else if (part === undefined ? [...wanted].every((p) => has(FALLBACK_LANGUAGE, p)) : has(FALLBACK_LANGUAGE, part))
      runtimeTranslationHooks.onMissingKey?.(key, i18next.language)
    else void partsIn(FALLBACK_LANGUAGE, part === undefined ? wanted : [part])
    return `⚠ MISSING I18N KEY: ${key}`
  },
  // KAN-209: published values can land after the first paint (a slow runtime
  // map), and KAN-992: so can the English bundle; `added` re-renders every
  // translated component when they do.
  react: { bindI18nStore: 'added' },
})

// i18next has no backend here, so its two calls that would fetch through one
// are replaced on this instance. `changeLanguage`: i18next switches at once;
// ours waits for the language's texts first. The last language asked for
// wins when two switches overlap.
const switchLanguage = i18next.changeLanguage.bind(i18next)
let lastAsked: string | undefined
// The switch under way right now, if one is: unlike `lastAsked`, cleared when
// that switch ends (done, overtaken or dropped), so a switch that did not
// happen leaves nothing behind for `needTexts` to fetch. It stays set until
// i18next has taken the language, so a screen that asks in between fetches the
// new language's part, not the old one's.
let switchingTo: SupportedLanguage | undefined
i18next.changeLanguage = async (language, callback): Promise<TFunction> => {
  lastAsked = language
  if (language === undefined || !isSupported(language)) return switchLanguage(language, callback)
  switchingTo = language
  try {
    const somethingToShow = await textsIn(language)
    // Overtaken by a later switch, or nothing to show in that language (neither
    // its bundle nor English's could be fetched): the screen stays as it is.
    if (lastAsked !== language || !somethingToShow) {
      callback?.(null, i18next.t)
      return i18next.t
    }
    return await switchLanguage(language, callback)
  } finally {
    if (switchingTo === language) switchingTo = undefined
  }
}

let handedIn: () => void = () => {}
const loadersHandedIn = new Promise<void>((resolve) => {
  handedIn = resolve
})

// `loadLanguages` fetches a language's own texts, every part asked for so far,
// without switching to it (a test that reads the texts it expects; the app has
// no caller).
i18next.loadLanguages = async (languages, callback): Promise<void> => {
  const list = (typeof languages === 'string' ? [languages] : languages).filter(isSupported)
  await Promise.all(list.map((language) => partsIn(language, wanted)))
  callback?.(null, i18next.t)
}

/** Resolves once the start language's `core` is in (or could not be fetched,
 * which falls back to English); main.tsx renders nothing before it. */
export const i18nReady: Promise<unknown> = Promise.all([initialised, loadersHandedIn]).then(async () => {
  const start = storedUiLanguage()
  await textsIn(start)
  // The texts arrived after i18next took the language: say it again, so that
  // `resolvedLanguage` is the language whose texts are shown.
  if (lastAsked === undefined) await switchLanguage(start)
})

/** Says how the texts are fetched and starts fetching the start language's
 * `core`. Called once, by the entry (main.tsx) and by the shared test setup,
 * with `bundleLoaders.ts`; a later call changes nothing. Answers `i18nReady`. */
export function fetchTextsWith(texts: TextSource): Promise<unknown> {
  source ??= texts
  handedIn()
  return i18nReady
}

// KAN-160: i18next's built-in `number` formatter is Intl's own number format in the
// active language — fr-CH would render `{{count, number}}` as `12 500`.
// Replace it with the app's one Swiss number formatter, so a count in a
// translated string reads `12'500` in all four languages, like every other
// number on screen and on the printed document. `{{count}}` keeps its raw
// value for plural selection; the format applies to the rendered text only.
// The bundles write every count as `{{count, number}}` (enforced by
// architecture/no-locale-number-format.test.ts).
// A value that is not a number passes through as-is rather than rendering
// "NaN" (i18next does not call formatters for a missing variable at all).
i18next.services.formatter?.add('number', (value) => {
  const n = typeof value === 'number' ? value : Number(value)
  return value != null && value !== '' && Number.isFinite(n) ? formatNumber(n) : String(value ?? '')
})

export default i18next

const SWISS_LOCALE: Record<SupportedLanguage, string> = {
  de: 'de-CH',
  fr: 'fr-CH',
  it: 'it-CH',
  en: 'en-CH',
}

/** Swiss locale tag for the active UI language — FR-13's "de-CH / fr-CH /
 * it-CH / en-CH locales" for Intl date/number/currency formatting. */
export function toSwissLocale(language: SupportedLanguage): string {
  return SWISS_LOCALE[language]
}

/** KAN-1027: the page names its language to browsers and screen readers —
 * `<html lang>` is the active UI language's Swiss tag (`de-CH`, `fr-CH`,
 * `it-CH`, `en-CH`), set before the first paint and again on every switch.
 * index.html carries `de-CH` for the moment before this runs: German is the
 * start language when no preference is stored (`storedUiLanguage`). */
export function applyDocumentLanguage(language: string | undefined): void {
  if (typeof document === 'undefined' || !language) return
  const base = language.split('-')[0]
  if (!(SUPPORTED_LANGUAGES as readonly string[]).includes(base)) return
  document.documentElement.lang = toSwissLocale(base as SupportedLanguage)
}

applyDocumentLanguage(storedUiLanguage())
i18next.on('languageChanged', applyDocumentLanguage)
