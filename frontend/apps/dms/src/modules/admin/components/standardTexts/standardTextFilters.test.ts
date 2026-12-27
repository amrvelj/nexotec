import { describe, expect, it } from 'vitest'
import type { StandardTextRead } from '../../../../api/types'
import { buildStandardTextFilterFields, filterStandardTexts, languageCount } from './standardTextFilters'
import { groupTexts } from './standardTextModel'

// KAN-1207: «Zuletzt geändert» — the latest change to any language, an instant — filters by the calendar day it falls
// on in Europe/Zurich, the day its cell shows there (ADR-389).

const fields = buildStandardTextFilterFields((key) => key)
const text = (overrides: Partial<StandardTextRead>): StandardTextRead =>
  ({
    id: 's-de', dealershipId: null, locationId: null, scope: 'dealership', code: 'offer.intro', category: 'document', appliesTo: 'offer',
    slot: 'intro', language: 'de', title: 'Einleitung', body: '', source: 'platform_seed', overriddenFromId: null, seedChanged: false,
    isDefault: true, active: true, sortOrder: 0, templateApproved: false, providerTemplateId: null, version: 1,
    updatedAt: '2026-01-01T10:00:00Z', ...overrides,
  }) as StandardTextRead
const day = (condition: 'onOrAfter' | 'onOrBefore', value: string) => [{ id: 'p', fieldId: 'updatedAt', type: 'date' as const, condition, value }]

describe('filterStandardTexts — «Zuletzt geändert» by its day in Europe/Zurich', () => {
  it('an instant just before midnight UTC is the next day in Zurich (winter, UTC+1)', () => {
    // 23:30 UTC on 11 March is 00:30 on 12 March in Zurich; the latest of the languages counts.
    const [late] = groupTexts([text({}), text({ id: 's-fr', language: 'fr', updatedAt: '2026-03-11T23:30:00Z' })])
    expect(filterStandardTexts([late], day('onOrAfter', '2026-03-12'), fields, 'de', 'de-CH')).toEqual([late])
    expect(filterStandardTexts([late], day('onOrBefore', '2026-03-11'), fields, 'de', 'de-CH')).toEqual([])
  })

  it('a summer instant uses Zurich summer time (UTC+2)', () => {
    // 22:30 UTC on 1 July is 00:30 on 2 July in Zurich.
    const [summer] = groupTexts([text({ updatedAt: '2026-07-01T22:30:00Z' })])
    expect(filterStandardTexts([summer], day('onOrAfter', '2026-07-02'), fields, 'de', 'de-CH')).toEqual([summer])
    expect(filterStandardTexts([summer], day('onOrBefore', '2026-07-01'), fields, 'de', 'de-CH')).toEqual([])
  })
})

describe('languageCount', () => {
  it('counts the languages with a text, the seed or the Betrieb\'s own', () => {
    const [entry] = groupTexts([text({}), text({ id: 's-it', language: 'it' }), text({ id: 'o-en', language: 'en', source: 'dealer', dealershipId: 'd-1' })])
    expect(languageCount(entry)).toBe(3)
  })
})
