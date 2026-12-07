// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, render, screen } from '@testing-library/react'
import { useTranslation } from 'react-i18next'

import { installFakeBackend, status } from '../test/fakeBackend'

// KAN-992 — no language ships with the app, and English, the fallback, is
// fetched only when it is needed: as the user's own language, when a
// language's bundle cannot be fetched, and when a key is missing from the
// active language. The shared test setup fetches English up front for every
// other test; each test here starts i18n afresh, as a page load does, with
// the four bundles replaced by small ones that count how often they are asked
// for and can be held back or made to fail.
const bundles = vi.hoisted(() => {
  type Language = 'de' | 'fr' | 'it' | 'en'
  const texts: Record<Language, Record<string, Record<string, string>>> = {
    de: { common: { retry: 'Erneut versuchen' } },
    fr: { common: { retry: 'Réessayer' } },
    it: { common: { retry: 'Riprova' } },
    en: { common: { retry: 'Retry', refresh: 'Refresh' } },
  }
  const state = {
    asked: { de: 0, fr: 0, it: 0, en: 0 } as Record<Language, number>,
    unreachable: new Set<Language>(),
    held: new Map<Language, Promise<void>>(),
  }
  return {
    state,
    /** What fetching a language's bundle does in this file. */
    async read(language: Language) {
      state.asked[language] += 1
      await state.held.get(language)
      if (state.unreachable.has(language)) throw new Error('chunk not reachable')
      return { default: texts[language] }
    },
    /** Holds a language's bundle back until the returned function is called. */
    hold(language: Language): () => void {
      let release: () => void = () => {}
      state.held.set(
        language,
        new Promise<void>((resolve) => {
          release = resolve
        }),
      )
      return () => release()
    },
  }
})
vi.mock('./bundleLoaders', () => ({
  onDemandBundleLoaders: {
    de: () => bundles.read('de'),
    fr: () => bundles.read('fr'),
    it: () => bundles.read('it'),
    en: () => bundles.read('en'),
  },
}))

/** A page load: the module registry is emptied, so `./index` starts again,
 * and the bundles' fetches are handed in as main.tsx does. */
async function pageLoad(storedLanguage?: string) {
  window.localStorage.clear()
  if (storedLanguage) {
    window.localStorage.setItem('dms.preferences.ui', JSON.stringify({ schemaVersion: 1, uiLanguage: storedLanguage }))
  }
  vi.resetModules()
  const i18n = await import('./index')
  const i18nReady = i18n.fetchTextsWith((await import('./bundleLoaders')).onDemandBundleLoaders)
  return { default: i18n.default, i18nReady, runtimeTranslationHooks: i18n.runtimeTranslationHooks }
}

function Probe({ k }: { k: string }) {
  const { t } = useTranslation()
  return <span data-testid="text">{t(k)}</span>
}

beforeEach(() => {
  bundles.state.asked = { de: 0, fr: 0, it: 0, en: 0 }
  bundles.state.unreachable.clear()
  bundles.state.held.clear()
})

afterEach(() => {
  window.localStorage.clear()
})

describe('English is fetched only when it is needed (KAN-992)', () => {
  it('a German user starts without the English bundle', async () => {
    const { default: i18n, i18nReady } = await pageLoad()
    await i18nReady
    expect(bundles.state.asked).toEqual({ de: 1, fr: 0, it: 0, en: 0 })
    expect(i18n.language).toBe('de')
    expect(i18n.resolvedLanguage).toBe('de')
    expect(i18n.hasResourceBundle('de', 'translation')).toBe(true)
    expect(i18n.hasResourceBundle('en', 'translation')).toBe(false)
    expect(i18n.t('common.retry')).toBe('Erneut versuchen')

    // A switch fetches the new language and still no English.
    await i18n.changeLanguage('fr')
    expect(i18n.language).toBe('fr')
    expect(i18n.t('common.retry')).toBe('Réessayer')
    expect(bundles.state.asked).toEqual({ de: 1, fr: 1, it: 0, en: 0 })
  })

  it('a user whose language is English fetches English and nothing else', async () => {
    const { default: i18n, i18nReady } = await pageLoad('en')
    await i18nReady
    expect(bundles.state.asked).toEqual({ de: 0, fr: 0, it: 0, en: 1 })
    expect(i18n.resolvedLanguage).toBe('en')
    expect(i18n.t('common.retry')).toBe('Retry')
  })

  it('a key the active language lacks shows its English text once English is in, and is not reported', async () => {
    const { default: i18n, i18nReady, runtimeTranslationHooks } = await pageLoad()
    const reported = vi.fn()
    runtimeTranslationHooks.onMissingKey = reported
    await i18nReady
    const release = bundles.hold('en')

    render(<Probe k="common.refresh" />)
    // English is on its way: asked for once, however often the key renders.
    expect(screen.getByTestId('text')).toHaveTextContent('⚠ MISSING I18N KEY: common.refresh')
    expect(i18n.t('common.refresh')).toBe('⚠ MISSING I18N KEY: common.refresh')
    expect(bundles.state.asked.en).toBe(1)

    await act(async () => {
      release()
      await vi.waitFor(() => expect(i18n.hasResourceBundle('en', 'translation')).toBe(true))
    })
    // Its arrival re-renders the screen; nobody had to switch or reload.
    expect(screen.getByTestId('text')).toHaveTextContent('Refresh')
    expect(i18n.language).toBe('de')
    expect(i18n.t('common.retry')).toBe('Erneut versuchen')
    expect(reported).not.toHaveBeenCalled()
    expect(bundles.state.asked.en).toBe(1)
  })

  it('a key no bundle has is reported only once English is in and lacks it too', async () => {
    const { default: i18n, i18nReady, runtimeTranslationHooks } = await pageLoad()
    const reported = vi.fn()
    runtimeTranslationHooks.onMissingKey = reported
    await i18nReady
    const release = bundles.hold('en')

    render(<Probe k="kan992.inNoBundle" />)
    expect(screen.getByTestId('text')).toHaveTextContent('⚠ MISSING I18N KEY: kan992.inNoBundle')
    expect(reported).not.toHaveBeenCalled()

    await act(async () => {
      release()
      await vi.waitFor(() => expect(i18n.hasResourceBundle('en', 'translation')).toBe(true))
    })
    expect(screen.getByTestId('text')).toHaveTextContent('⚠ MISSING I18N KEY: kan992.inNoBundle')
    expect(reported).toHaveBeenCalledWith('kan992.inNoBundle', 'de')
    expect(bundles.state.asked.en).toBe(1)
  })

  it('a start language that cannot be fetched is shown in English', async () => {
    bundles.state.unreachable.add('de')
    const { default: i18n, i18nReady } = await pageLoad()
    await i18nReady
    expect(bundles.state.asked).toEqual({ de: 3, fr: 0, it: 0, en: 1 }) // the first read and its two retries
    expect(i18n.language).toBe('de')
    expect(i18n.resolvedLanguage).toBe('en')
    expect(i18n.hasResourceBundle('de', 'translation')).toBe(false)
    expect(i18n.t('common.retry')).toBe('Retry')
  })

  it('a switch does not happen when neither the language nor English can be fetched, and the next one asks again', async () => {
    const { default: i18n, i18nReady } = await pageLoad()
    await i18nReady
    bundles.state.unreachable.add('fr').add('en')

    const answered = vi.fn()
    await i18n.changeLanguage('fr', answered)
    expect(bundles.state.asked).toEqual({ de: 1, fr: 3, it: 0, en: 3 })
    // The screen keeps the language it has: no keys, no markers.
    expect(i18n.language).toBe('de')
    expect(i18n.t('common.retry')).toBe('Erneut versuchen')
    expect(answered).toHaveBeenCalledTimes(1)

    bundles.state.unreachable.clear()
    await i18n.changeLanguage('fr')
    expect(i18n.language).toBe('fr')
    expect(i18n.t('common.retry')).toBe('Réessayer')
    expect(bundles.state.asked).toEqual({ de: 1, fr: 4, it: 0, en: 3 })
  })

  it('loadLanguages fetches a language without switching to it, and no English with it', async () => {
    const { default: i18n, i18nReady } = await pageLoad()
    await i18nReady
    await i18n.loadLanguages('it')
    expect(i18n.language).toBe('de')
    expect(i18n.getFixedT('it')('common.retry')).toBe('Riprova')
    expect(bundles.state.asked).toEqual({ de: 1, fr: 0, it: 1, en: 0 })
  })

  it('the last language asked for wins when two switches overlap', async () => {
    const { default: i18n, i18nReady } = await pageLoad()
    await i18nReady
    const releaseFrench = bundles.hold('fr')

    const toFrench = i18n.changeLanguage('fr')
    await i18n.changeLanguage('it')
    expect(i18n.language).toBe('it')
    releaseFrench()
    await toFrench
    expect(i18n.language).toBe('it')
    expect(i18n.t('common.retry')).toBe('Riprova')
  })

  it('English’s published values back a key no bundle has without the English bundle (KAN-209)', async () => {
    installFakeBackend([
      {
        method: 'GET',
        match: /^\/i18n\/(de|fr|it|en)$/,
        handler: (req) => {
          const language = req.pathname.split('/').pop()!
          return { language, version: 1, values: language === 'en' ? { 'kan992.publishedInEnglishOnly': 'Published in English' } : {} }
        },
      },
      { method: 'POST', match: /^\/i18n\/missing-translations$/, handler: () => status(202, { recorded: 1 }) },
    ])
    const { default: i18n, i18nReady } = await pageLoad()
    const { startRuntimeTranslations, resetRuntimeTranslationsForTests } = await import('./runtimeTranslations')
    try {
      await Promise.all([i18nReady, startRuntimeTranslations()])
      await vi.waitFor(() => expect(i18n.t('kan992.publishedInEnglishOnly')).toBe('Published in English'))
      expect(i18n.t('common.retry')).toBe('Erneut versuchen')
      expect(bundles.state.asked.en).toBe(0)
    } finally {
      resetRuntimeTranslationsForTests()
    }
    // Taken back with the rest of the published values: nothing of English is left.
    expect(i18n.hasResourceBundle('en', 'translation')).toBe(false)
  })
})
