// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'

// KAN-1027 — `<html lang>` stayed «en» in every language, so a screen reader read German,
// French and Italian with English pronunciation. It is the active UI language's Swiss tag
// from the start (before the first paint: the module sets it as i18n starts) and after
// every switch.

const TAG = { de: 'de-CH', fr: 'fr-CH', it: 'it-CH', en: 'en-CH' } as const

async function startIn(language: keyof typeof TAG) {
  window.localStorage.setItem('dms.preferences.ui', JSON.stringify({ schemaVersion: 1, uiLanguage: language }))
  document.documentElement.lang = 'en' // what index.html said before KAN-1027
  // A page load with this mirror: i18n starts afresh, and the entry hands it the bundle
  // loaders (main.tsx, KAN-992).
  vi.resetModules()
  const started = await import('./index')
  const i18nReady = started.fetchTextsWith((await import('./bundleLoaders')).onDemandBundleLoaders)
  return { ...started, i18nReady }
}

afterEach(() => {
  window.localStorage.removeItem('dms.preferences.ui')
})

describe('<html lang> is the UI language (KAN-1027)', () => {
  it.each(Object.entries(TAG) as [keyof typeof TAG, string][])(
    'starts as %s → %s, before the language bundle is in',
    async (language, tag) => {
      const { i18nReady } = await startIn(language)
      expect(document.documentElement.lang).toBe(tag)
      await i18nReady
      expect(document.documentElement.lang).toBe(tag)
    },
  )

  it('follows every switch', async () => {
    const { default: i18n, i18nReady } = await startIn('de')
    await i18nReady
    for (const language of ['fr', 'it', 'en', 'de'] as const) {
      await i18n.changeLanguage(language)
      expect(document.documentElement.lang).toBe(TAG[language])
    }
  })
})
