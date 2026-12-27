import { describe, expect, it } from 'vitest'
import i18n from '../i18n'
import '../test/texts'
import { checklistItemDescription, checklistItemTitle, settingLabel } from './checklistItem'

// KAN-805 PR-3: a setting of the settings store is a checklist item (a code with a dot).
// KAN-1336: in the guide it has words of its own, what to do and why; a setting the guide has no
// words for yet keeps the setting's label and the shared sentence.
const SETTINGS = ['labour_rates.rates_entered', 'planning.grid_minutes', 'planning.slot_minutes']

describe('checklist item words', () => {
  const t = i18n.getFixedT('de')

  it('names and describes a platform or contributed item from the guide', () => {
    expect(checklistItemTitle(t, 'bank_account')).toBe(t('setup.items.bank_account.title'))
    expect(checklistItemDescription(t, 'bank_account')).toBe(t('setup.items.bank_account.description'))
    expect(checklistItemTitle(t, 'planner_resources')).toBe('Personen und Arbeitsplätze im Planer')
  })

  it.each(['de', 'fr', 'it', 'en'])('%s: each setting of the guide says what to do and why in its own words', (language) => {
    const words = i18n.getFixedT(language)
    const shared = words('setup.settingItem.description')
    const descriptions = SETTINGS.map((code) => checklistItemDescription(words, code))
    expect(descriptions).not.toContain(shared)
    expect(new Set(descriptions).size).toBe(SETTINGS.length)
  })

  it('calls the net or incl. VAT choice what it is, never «Stundenansätze erfasst»', () => {
    expect(checklistItemTitle(t, 'labour_rates.rates_entered')).toBe('Stundenansätze netto oder inkl. MWST')
  })

  it('a setting without words of its own keeps its label and the shared sentence', () => {
    expect(checklistItemTitle(t, 'aftersales.time_unit')).toBe(settingLabel(t, 'aftersales.time_unit'))
    expect(checklistItemDescription(t, 'aftersales.time_unit')).toBe(t('setup.settingItem.description'))
  })

  it('a refusal names a setting by the label its own screen shows', () => {
    expect(settingLabel(t, 'labour_rates.rates_entered')).toBe(t('settings.keys.labour_rates.rates_entered.label'))
  })
})
