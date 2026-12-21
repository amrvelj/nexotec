// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { renderHook } from '@testing-library/react'
import i18n from '../i18n'
import { useFilterEditorLabels } from './useFilterEditorLabels'
import { useGridFilterPanelLabels, useHeadingFilterLabels } from './useGridFilterLabels'

// KAN-1204 PR 3d (ADR-377 (2)): the heading's sign, «Filter»'s field list and a rank-sorted column's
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
  return [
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
    ['de', ['Filtern nach', 'Status, gefiltert', 'Filtern, sortieren, ausblenden: Status', 'Filter ändern: Status', 'Aufsteigend', 'Absteigend']],
    ['fr', ['Filtrer par', 'Status, filtré', 'Filtrer, trier, masquer : Status', 'Modifier le filtre : Status', 'Croissant', 'Décroissant']],
    ['it', ['Filtra per', 'Status, filtrato', 'Filtra, ordina, nascondi: Status', 'Modifica filtro: Status', 'Crescente', 'Decrescente']],
    ['en', ['Filter by', 'Status, filtered', 'Filter, sort, hide: Status', 'Change filter: Status', 'Ascending', 'Descending']],
  ])('%s', async (lng, expected) => {
    await i18n.changeLanguage(lng)
    expect(words()).toEqual(expected)
  })
})
