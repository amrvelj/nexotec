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
// for and can be held back or made to fail. Each language has two parts here:
// `core` (fetched before the first paint) and `sales` (fetched when a screen
// needs it); `asked` counts the reads of `core`, `askedSales` of `sales`.
const bundles = vi.hoisted(() => {
  type Language = 'de' | 'fr' | 'it' | 'en'
  type Part = 'core' | 'sales'
  const texts: Record<Language, Record<Part, Record<string, Record<string, string>>>> = {
    de: { core: { common: { retry: 'Erneut versuchen' } }, sales: { salesList: { title: 'Verkauf' } } },
    fr: { core: { common: { retry: 'Réessayer' } }, sales: { salesList: { title: 'Ventes' } } },
    it: { core: { common: { retry: 'Riprova' } }, sales: { salesList: { title: 'Vendite' } } },
    en: { core: { common: { retry: 'Retry', refresh: 'Refresh' } }, sales: { salesList: { title: 'Sales', subtitle: 'All deals' } } },
  }
  const state = {
    asked: { de: 0, fr: 0, it: 0, en: 0 } as Record<Language, number>,
    askedSales: { de: 0, fr: 0, it: 0, en: 0 } as Record<Language, number>,
    unreachable: new Set<string>(),
    held: new Map<string, Promise<void>>(),
  }
  return {
    state,
    /** What fetching a part of a language does in this file. `unreachable`
     * and `held` take a language (its `core`) or `<language>.sales`. */
    async read(language: Language, part: Part = 'core') {
      const name = part === 'core' ? language : `${language}.${part}`
      if (part === 'core') state.asked[language] += 1
      else state.askedSales[language] += 1
      await state.held.get(name)
      if (state.unreachable.has(name)) throw new Error('chunk not reachable')
      return { default: texts[language][part] }
    },
    /** Holds a language's bundle back until the returned function is called. */
    hold(name: string): () => void {
      let release: () => void = () => {}
      state.held.set(
        name,
        new Promise<void>((resolve) => {
          release = resolve
        }),
      )
      return () => release()
    },
  }
})
vi.mock('./bundleLoaders', () => ({
  onDemandTexts: {
    loaders: Object.fromEntries(
      (['de', 'fr', 'it', 'en'] as const).map((language) => [
        language,
        { core: () => bundles.read(language), sales: () => bundles.read(language, 'sales') },
      ]),
    ),
    partOf: { common: 'core', salesList: 'sales' },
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
  const i18nReady = i18n.fetchTextsWith((await import('./bundleLoaders')).onDemandTexts)
  return { default: i18n.default, i18nReady, runtimeTranslationHooks: i18n.runtimeTranslationHooks, needTexts: i18n.needTexts }
}

function Probe({ k }: { k: string }) {
  const { t } = useTranslation()
  return <span data-testid="text">{t(k)}</span>
}

beforeEach(() => {
  bundles.state.asked = { de: 0, fr: 0, it: 0, en: 0 }
  bundles.state.askedSales = { de: 0, fr: 0, it: 0, en: 0 }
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

describe('a screen\'s texts load with the screen (KAN-992, ADR-293)', () => {
  it('the first paint needs `core` only; a screen\'s part is fetched when it asks, in the language on screen only', async () => {
    const { default: i18n, i18nReady, needTexts } = await pageLoad()
    await i18nReady
    expect(bundles.state.askedSales).toEqual({ de: 0, fr: 0, it: 0, en: 0 })

    const release = bundles.hold('de.sales')
    let shown: boolean | undefined
    const asking = needTexts(['sales']).then((answer) => {
      shown = answer
    })
    await new Promise((resolve) => setTimeout(resolve, 20))
    // Not answered before the texts are in: lazyPage paints nothing till then.
    expect(shown).toBeUndefined()
    release()
    await asking
    expect(shown).toBe(true)
    expect(i18n.t('salesList.title')).toBe('Verkauf')
    expect(i18n.t('common.retry')).toBe('Erneut versuchen')
    expect(bundles.state.askedSales).toEqual({ de: 1, fr: 0, it: 0, en: 0 })

    // Asked again (another screen of the part): nothing is fetched again.
    await needTexts(['sales'])
    expect(bundles.state.askedSales.de).toBe(1)
  })

  it('a switch fetches every part asked for so far before it switches', async () => {
    const { default: i18n, i18nReady, needTexts } = await pageLoad()
    await i18nReady
    await needTexts(['sales'])
    const release = bundles.hold('fr.sales')
    const switching = i18n.changeLanguage('fr')
    await new Promise((resolve) => setTimeout(resolve, 20))
    // French core is in, its sales part is not: the screen stays German.
    expect(i18n.language).toBe('de')
    release()
    await switching
    expect(i18n.language).toBe('fr')
    expect(i18n.t('salesList.title')).toBe('Ventes')
    expect(bundles.state.askedSales).toEqual({ de: 1, fr: 1, it: 0, en: 0 })
  })

  it('a screen that names no part waits for every part', async () => {
    const { default: i18n, i18nReady, needTexts } = await pageLoad()
    await i18nReady
    expect(await needTexts()).toBe(true)
    expect(bundles.state.askedSales.de).toBe(1)
    expect(i18n.t('salesList.title')).toBe('Verkauf')
  })

  it('a key of a part no screen asked for fetches that part, and is not reported', async () => {
    const { default: i18n, i18nReady, runtimeTranslationHooks } = await pageLoad()
    const reported = vi.fn()
    runtimeTranslationHooks.onMissingKey = reported
    await i18nReady

    render(<Probe k="salesList.title" />)
    expect(screen.getByTestId('text')).toHaveTextContent('⚠ MISSING I18N KEY: salesList.title')
    await act(async () => {
      await vi.waitFor(() => expect(i18n.t('salesList.title')).toBe('Verkauf'))
    })
    expect(screen.getByTestId('text')).toHaveTextContent('Verkauf')
    expect(reported).not.toHaveBeenCalled()
    // German's part, not English's.
    expect(bundles.state.askedSales).toEqual({ de: 1, fr: 0, it: 0, en: 0 })
  })

  it('a key a part lacks fetches English\'s part of it, not English\'s other parts', async () => {
    const { default: i18n, i18nReady, needTexts, runtimeTranslationHooks } = await pageLoad()
    const reported = vi.fn()
    runtimeTranslationHooks.onMissingKey = reported
    await i18nReady
    await needTexts(['sales'])

    render(<Probe k="salesList.subtitle" />)
    expect(screen.getByTestId('text')).toHaveTextContent('⚠ MISSING I18N KEY: salesList.subtitle')
    await act(async () => {
      await vi.waitFor(() => expect(i18n.t('salesList.subtitle')).toBe('All deals'))
    })
    expect(screen.getByTestId('text')).toHaveTextContent('All deals')
    expect(bundles.state.askedSales.en).toBe(1)
    expect(bundles.state.asked.en).toBe(0)
    expect(reported).not.toHaveBeenCalled()
  })

  it('a switch that did not happen leaves nothing behind: a later screen fetches the language on screen only', async () => {
    const { default: i18n, i18nReady, needTexts } = await pageLoad()
    await i18nReady
    bundles.state.unreachable.add('fr').add('en')
    await i18n.changeLanguage('fr')
    expect(i18n.language).toBe('de')
    bundles.state.unreachable.clear()

    expect(await needTexts(['sales'])).toBe(true)
    expect(bundles.state.askedSales).toEqual({ de: 1, fr: 0, it: 0, en: 0 })
  })

  it('a screen that asks while a switch waits for its texts gets its part in both languages', async () => {
    const { default: i18n, i18nReady, needTexts } = await pageLoad()
    await i18nReady
    const release = bundles.hold('fr')
    const switching = i18n.changeLanguage('fr')
    const asking = needTexts(['sales'])
    release()
    await Promise.all([switching, asking])
    expect(i18n.language).toBe('fr')
    expect(i18n.t('salesList.title')).toBe('Ventes')
    expect(bundles.state.askedSales).toEqual({ de: 1, fr: 1, it: 0, en: 0 })
  })

  it('a screen that asks just after a switch\'s texts arrived, before it switched, gets its part in the new language', async () => {
    // The switch's texts are in a few microtasks before i18next takes the
    // language; a screen asking in that gap must still fetch the new
    // language's part. Every moment of that gap is tried.
    for (let ticks = 0; ticks <= 30; ticks += 1) {
      bundles.state.askedSales = { de: 0, fr: 0, it: 0, en: 0 }
      bundles.state.held.clear()
      const { default: i18n, i18nReady, needTexts } = await pageLoad()
      await i18nReady
      const release = bundles.hold('fr')
      const switching = i18n.changeLanguage('fr')
      release()
      for (let tick = 0; tick < ticks; tick += 1) await Promise.resolve()
      const asking = needTexts(['sales'])
      await Promise.all([switching, asking])
      expect(i18n.language, `asked ${ticks} microtasks after the release`).toBe('fr')
      expect(bundles.state.askedSales.fr, `asked ${ticks} microtasks after the release`).toBe(1)
      expect(i18n.t('salesList.title'), `asked ${ticks} microtasks after the release`).toBe('Ventes')
    }
  })

  it('the published values are fetched once per language, not once per part (KAN-209)', async () => {
    const { i18nReady, needTexts, runtimeTranslationHooks } = await pageLoad()
    const fetchedFor = vi.fn(async () => {})
    runtimeTranslationHooks.beforeBundleStored = fetchedFor
    await i18nReady
    expect(fetchedFor.mock.calls).toEqual([['de']])
    await needTexts(['sales'])
    expect(fetchedFor.mock.calls).toEqual([['de']])
  })

  it('a part that cannot be fetched shows in English; when English\'s cannot be either, the screen is told', async () => {
    const { default: i18n, i18nReady, needTexts } = await pageLoad()
    await i18nReady
    bundles.state.unreachable.add('de.sales')
    expect(await needTexts(['sales'])).toBe(true)
    expect(bundles.state.askedSales).toEqual({ de: 3, fr: 0, it: 0, en: 1 }) // the first read and its two retries
    expect(i18n.t('salesList.title')).toBe('Sales')
    expect(i18n.t('common.retry')).toBe('Erneut versuchen')

    const { needTexts: afresh, i18nReady: ready } = await pageLoad()
    await ready
    bundles.state.unreachable.add('de.sales').add('en.sales')
    // lazyPage then shows the reload screen (RouteSuspense.render.test.tsx).
    expect(await afresh(['sales'])).toBe(false)
  })
})
