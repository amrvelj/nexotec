import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

// KAN-438 — French and Italian load on demand, so a user whose last language was
// one of them would see German until the bundle arrived if the app painted at
// once. main.tsx renders only inside `i18nReady.then(...)`, exactly once.
const MAIN = join(dirname(fileURLToPath(import.meta.url)), '..', 'main.tsx')

describe('the first paint waits for the start language (KAN-438)', () => {
  it('main.tsx creates the root only inside i18nReady.then', () => {
    const main = readFileSync(MAIN, 'utf8')
    const ready = main.indexOf('i18nReady.then(')
    expect(ready).toBeGreaterThan(-1)
    expect(main.match(/createRoot\(/g)).toHaveLength(1)
    expect(main.indexOf('createRoot(')).toBeGreaterThan(ready)
  })

  // KAN-992 — no language ships with the app, and `i18n/index.ts` does not know
  // how to fetch one: main.tsx hands the four fetches in. Without that call
  // `i18nReady` never resolves and the app never paints.
  it('main.tsx hands the language fetches in, before it waits', () => {
    const main = readFileSync(MAIN, 'utf8')
    expect(main).toContain("import { onDemandTexts } from './i18n/bundleLoaders'")
    const handedIn = main.indexOf('fetchTextsWith(onDemandTexts)')
    expect(handedIn).toBeGreaterThan(-1)
    expect(main.indexOf('i18nReady.then(')).toBeGreaterThan(handedIn)
  })
  // KAN-1655 — the layouts and views kept under names that say no user are nobody's: they go before a screen reads.
  it('main.tsx removes the preference copies that name no user before it paints', () => {
    const main = readFileSync(MAIN, 'utf8')
    const removed = main.indexOf('\nremoveMirrorsOfNobody()')
    expect(removed).toBeGreaterThan(-1)
    expect(main.indexOf('i18nReady.then(')).toBeGreaterThan(removed)
  })
})
