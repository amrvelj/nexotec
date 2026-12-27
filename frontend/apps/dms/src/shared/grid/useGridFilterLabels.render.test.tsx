// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { renderHook } from '@testing-library/react'
import i18n from '../../i18n'
import { useFilterEditorLabels } from './useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from './useGridFilterLabels'
import { useColumnChooserLabels } from './useColumnChooserLabels'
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
  const sortedBy = renderHook(() => useGridSortedByLabel()).result.current
  const automatic = renderHook(() => useColumnChooserLabels()).result.current.automatic!
  return [
    automatic.auto,
    automatic.own,
    automatic.reset,
    sortedBy('Standtage', 'desc'),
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
    ['de', ['Automatisch: so viele Spalten, wie auf den Bildschirm passen.', 'Eigene Auswahl. Die übrigen Spalten füllen weiter die freie Breite.', 'Wieder automatisch', 'sortiert nach Standtage ▼', 'Filter entfernen: Status', 'Alle entfernen', 'Filtern nach', 'Status, gefiltert', 'Filtern, sortieren, ausblenden: Status', 'Filter ändern: Status', 'Aufsteigend', 'Absteigend']],
    ['fr', ['Automatique : autant de colonnes que l’écran en contient.', 'Choix personnel. Les autres colonnes continuent de remplir la largeur libre.', 'Revenir à l’automatique', 'trié par Standtage ▼', 'Retirer le filtre : Status', 'Tout retirer', 'Filtrer par', 'Status, filtré', 'Filtrer, trier, masquer : Status', 'Modifier le filtre : Status', 'Croissant', 'Décroissant']],
    ['it', ['Automatico: tante colonne quante ne entrano nello schermo.', 'Scelta personale. Le altre colonne continuano a riempire la larghezza libera.', 'Di nuovo automatico', 'ordinato per Standtage ▼', 'Rimuovi filtro: Status', 'Rimuovi tutti', 'Filtra per', 'Status, filtrato', 'Filtra, ordina, nascondi: Status', 'Modifica filtro: Status', 'Crescente', 'Decrescente']],
    ['en', ['Automatic: as many columns as fit the screen.', 'Your own choice. The other columns still fill the free width.', 'Automatic again', 'sorted by Standtage ▼', 'Remove filter: Status', 'Remove all', 'Filter by', 'Status, filtered', 'Filter, sort, hide: Status', 'Change filter: Status', 'Ascending', 'Descending']],
  ])('%s', async (lng, expected) => {
    await i18n.changeLanguage(lng)
    expect(words()).toEqual(expected)
  })
})
