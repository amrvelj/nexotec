// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { renderHook } from '@testing-library/react'
import i18n from '../i18n'
import { useGridToolbarLabels } from './useGridToolbarLabels'

// KAN-1204 (ADR-377 (1)): the toolbar line's words come from the bundles, in the drawing's
// wording. Hardcoded expectations, not i18n.t(): a wrong or missing key must fail here.

afterEach(async () => {
  await i18n.changeLanguage('de')
})

function labels() {
  return renderHook(() => useGridToolbarLabels()).result.current
}

describe('useGridToolbarLabels (KAN-1204)', () => {
  it('German: the drawing\'s words, counts read out, the chooser without a trigger', async () => {
    await i18n.changeLanguage('de')
    const L = labels()
    expect([L.views, L.filter, L.view, L.rowHeight, L.compact, L.roomy, L.columns, L.refresh]).toEqual([
      'Ansichten',
      'Filter',
      'Ansicht',
      'Zeilenhöhe',
      'Kompakt',
      'Luftig',
      'Spalten',
      'Aktualisieren',
    ])
    expect(L.viewWithCount('Einkauf offen', '5')).toBe('Einkauf offen, 5')
    expect(L.filterWithCount(2)).toBe('Filter, 2 gesetzt')
    // Counts go through the Swiss number formatter (KAN-160); a tab's count arrives formatted.
    expect(L.filterWithCount(1200)).toBe("Filter, 1'200 gesetzt")
    expect(L.viewWithCount('Alle', "≥ 10'000")).toBe("Alle, ≥ 10'000")
    expect(L.columnChooser).not.toHaveProperty('trigger')
    expect(L.columnChooser.search).not.toMatch(/MISSING/)
  })

  it('French and Italian pick the plural from the count', async () => {
    await i18n.loadLanguages(['fr', 'it'])
    await i18n.changeLanguage('fr')
    expect(labels().filterWithCount(1)).toBe('Filtre, 1 actif')
    expect(labels().filterWithCount(3)).toBe('Filtre, 3 actifs')
    await i18n.changeLanguage('it')
    expect(labels().filterWithCount(1)).toBe('Filtro, 1 attivo')
    expect(labels().view).toBe('Visualizzazione')
  })
})
