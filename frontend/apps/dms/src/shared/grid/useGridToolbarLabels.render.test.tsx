// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { renderHook } from '@testing-library/react'
import i18n from '../../i18n'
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

  it("KAN-1284: a user's own views, in the drawing's words, in all four languages", async () => {
    await i18n.loadLanguages(['fr', 'it', 'en'])
    const expected: Record<string, string[]> = {
      de: ['Ansicht speichern', 'Name der Ansicht', 'Speichern', 'Aktionen für «Meine Occasionen»', 'Meine Occasionen, Standardansicht', 'Als Standard', 'Als Standard entfernen', 'Löschen', 'Ansicht «Meine Occasionen» löschen?', 'Abbrechen'],
      fr: ['Enregistrer la vue', 'Nom de la vue', 'Enregistrer', 'Actions pour « Meine Occasionen »', 'Meine Occasionen, vue par défaut', 'Définir par défaut', 'Ne plus utiliser par défaut', 'Supprimer', 'Supprimer la vue « Meine Occasionen » ?', 'Annuler'],
      it: ['Salva vista', 'Nome della vista', 'Salva', 'Azioni per «Meine Occasionen»', 'Meine Occasionen, vista predefinita', 'Imposta come predefinita', 'Rimuovi come predefinita', 'Elimina', 'Eliminare la vista «Meine Occasionen»?', 'Annulla'],
      en: ['Save view', 'View name', 'Save', 'Actions for “Meine Occasionen”', 'Meine Occasionen, default view', 'Set as default', 'Remove as default', 'Delete', 'Delete view “Meine Occasionen”?', 'Cancel'],
    }
    for (const [lng, words] of Object.entries(expected)) {
      await i18n.changeLanguage(lng)
      const O = labels().ownViews
      const name = 'Meine Occasionen'
      expect([O.saveView, O.namePlaceholder, O.save, O.actions(name), O.defaultName(name), O.setDefault, O.unsetDefault, O.delete, O.deleteQuestion(name), O.cancel], lng).toEqual(words)
    }
  })
})
