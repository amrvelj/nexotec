// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { I18nextProvider, useTranslation } from 'react-i18next'
import en from './locales/en'

// KAN-1025 — French and Italian plural rules have a third category, `many`,
// for exact millions (`new Intl.PluralRules('fr').select(1_000_000)` is
// `many`). i18next does not fall back from a missing `_many` to `_other`
// within the language: it goes to English, and since KAN-992 English is not
// even loaded then, so the screen showed the missing-key marker and then the
// English text. Each page load here starts i18n afresh, as the app does, with
// the real bundles and without English.

type LocaleTree = { [key: string]: string | LocaleTree }

function pluralKeys(tree: LocaleTree, prefix = ''): string[] {
  return Object.entries(tree).flatMap(([key, value]) => {
    const path = prefix ? `${prefix}.${key}` : key
    if (typeof value !== 'string') return pluralKeys(value, path)
    return key.endsWith('_other') ? [path.slice(0, -'_other'.length)] : []
  })
}

async function pageLoad(language: 'fr' | 'it') {
  window.localStorage.setItem('dms.preferences.ui', JSON.stringify({ schemaVersion: 1, uiLanguage: language }))
  vi.resetModules()
  const i18n = await import('./index')
  const { onDemandTexts } = await import('./bundleLoaders')
  await i18n.fetchTextsWith(onDemandTexts)
  await i18n.needTexts() // every part, so every plural key can be looked up
  return i18n.default
}

function Count({ count }: { count: number }) {
  const { t } = useTranslation()
  return <span data-testid="count">{t('common.filterBuilder.selectedCount', { count })}</span>
}

const EXACT_MILLIONS = [1_000_000, 3_000_000]

describe.each(['fr', 'it'] as const)('exact millions in %s (KAN-1025)', (language) => {
  it('render the language’s own text, never English and never the marker', async () => {
    const i18n = await pageLoad(language)
    expect(i18n.language).toBe(language)
    expect(new Intl.PluralRules(language).select(1_000_000)).toBe('many')

    // The page load's own i18next instance (the module registry was reset).
    render(
      <I18nextProvider i18n={i18n}>
        <Count count={1_000_000} />
      </I18nextProvider>,
    )
    const shown = screen.getByTestId('count').textContent ?? ''
    expect(shown).not.toContain('MISSING')
    expect(shown).toContain(language === 'fr' ? 'sélectionnées' : 'selezionati')
    expect(shown).not.toContain('selected')
    expect(i18n.hasResourceBundle('en', 'translation')).toBe(false)
  })

  it('every plural key answers in the language at every exact million, with English not loaded', async () => {
    const i18n = await pageLoad(language)
    const keys = pluralKeys(en as LocaleTree)
    expect(keys.length).toBeGreaterThan(20)
    const english = i18n.getFixedT('en')
    const wrong = keys.flatMap((key) =>
      EXACT_MILLIONS.flatMap((count) => {
        const text = i18n.t(key, { count })
        // Equal to the `_other` form of the language itself: the same words a
        // count of 2'000'001 shows (no new wording, KAN-1025).
        const other = i18n.t(`${key}_other`, { count })
        return text.includes('MISSING') || text !== other ? [`${key} @ ${count}: ${text}`] : []
      }),
    )
    expect(wrong).toEqual([])
    expect(english('common.filterBuilder.selectedCount', { count: 1_000_000 })).toContain('MISSING') // English truly absent
    expect(i18n.hasResourceBundle('en', 'translation')).toBe(false)
  })
})
