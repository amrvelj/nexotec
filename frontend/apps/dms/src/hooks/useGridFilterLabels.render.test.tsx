// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { renderHook } from '@testing-library/react'
import i18n from '../i18n'
import { useFilterEditorLabels } from './useFilterEditorLabels'
import { useGridFilterPanelLabels, useHeadingFilterLabels } from './useGridFilterLabels'
import { useGridToolbarLabels } from './useGridToolbarLabels'

// KAN-1204 PR 3d/3e (ADR-377 (2)): the chips line, the heading's sign, «Filter»'s field list and a rank-sorted column's
// sort words come from the bundles, in the drawing's wording (the Lager board: «Filtern nach»,
// «Filtern, sortieren, ausblenden: …», «Filter ändern: …») and Anto's (21.12.2026: «Aufsteigend» /
// «Absteigend»). Hardcoded expectations, not i18n.t(): a wrong or missing key must fail here.

afterEach(async () => {
  await i18n.changeLanguage('de')
})

function words() {
  const panel = renderHook(() => useGridFilterPanelLabels()).result.current
  const heading = renderHook(() => useHeadingFilterLabels()).result.current
  const editor = renderHook(() => useFilterEditorLabels()).result.current
  const toolbar = renderHook(() => useGridToolbarLabels()).result.current
  return [
    toolbar.removeFilter('Status'),
    toolbar.clearAllFilters,
    panel.filterBy,
    panel.filtered('Status'),
    heading.open('Status'),
    heading.change('Status'),
    editor.sortAscending.rank,
    editor.sortDescending.rank,
  ]
}

describe('the grid filter labels (KAN-1204 PR 3d)', () => {
  it.each([
    ['de', ['Filter entfernen: Status', 'Alle entfernen', 'Filtern nach', 'Status, gefiltert', 'Filtern, sortieren, ausblenden: Status', 'Filter ändern: Status', 'Aufsteigend', 'Absteigend']],
    ['fr', ['Retirer le filtre : Status', 'Tout retirer', 'Filtrer par', 'Status, filtré', 'Filtrer, trier, masquer : Status', 'Modifier le filtre : Status', 'Croissant', 'Décroissant']],
    ['it', ['Rimuovi filtro: Status', 'Rimuovi tutti', 'Filtra per', 'Status, filtrato', 'Filtra, ordina, nascondi: Status', 'Modifica filtro: Status', 'Crescente', 'Decrescente']],
    ['en', ['Remove filter: Status', 'Remove all', 'Filter by', 'Status, filtered', 'Filter, sort, hide: Status', 'Change filter: Status', 'Ascending', 'Descending']],
  ])('%s', async (lng, expected) => {
    await i18n.changeLanguage(lng)
    expect(words()).toEqual(expected)
  })
})
