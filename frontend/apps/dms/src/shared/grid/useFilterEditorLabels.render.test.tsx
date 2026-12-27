// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { renderHook } from '@testing-library/react'
import i18n from '../../i18n'
import { useFilterEditorLabels } from './useFilterEditorLabels'

// KAN-1204 PR 3c (ADR-377 (2)): the filter editor's words come from the bundles, in the drawing's
// wording (the Lager board: «↑ A bis Z», «mindestens», «Nur leere», «Spalte ausblenden»). Hardcoded
// expectations, not i18n.t(): a wrong or missing key must fail here.

afterEach(async () => {
  await i18n.changeLanguage('de')
})

const labels = () => renderHook(() => useFilterEditorLabels()).result.current

describe('useFilterEditorLabels (KAN-1204)', () => {
  it('German: the drawing\'s words', async () => {
    await i18n.changeLanguage('de')
    const L = labels()
    expect([L.sortAscending.text, L.sortDescending.text, L.sortAscending.number, L.sortDescending.number]).toEqual([
      'A bis Z',
      'Z bis A',
      'Kleinste',
      'Grösste',
    ])
    expect([L.sortAscending.date, L.sortDescending.date, L.back, L.close]).toEqual(['Älteste', 'Neueste', 'Alle Felder', 'Schliessen'])
    expect([L.atLeast, L.atMost, L.rangeTo, L.contains, L.onlyEmpty, L.emptyValue]).toEqual([
      'mindestens',
      'höchstens',
      'bis',
      'enthält …',
      'Nur leere',
      '(leer)',
    ])
    expect([L.removeFilter, L.hideColumn, L.yes, L.no]).toEqual(['Filter entfernen', 'Spalte ausblenden', 'Ja', 'Nein'])
    expect(L.dateHint).toBe('Datum (TT.MM.JJJJ) oder nur das Jahr.')
    expect(L.containsLabel('Marke')).toBe('Marke enthält')
  })

  it('French, Italian and English carry their own words', async () => {
    for (const [lng, onlyEmpty, hide] of [
      ['fr', 'Seulement les vides', 'Masquer la colonne'],
      ['it', 'Solo vuoti', 'Nascondi colonna'],
      ['en', 'Empty only', 'Hide column'],
    ] as const) {
      await i18n.changeLanguage(lng)
      const L = labels()
      expect([L.onlyEmpty, L.hideColumn], lng).toEqual([onlyEmpty, hide])
    }
  })
})
