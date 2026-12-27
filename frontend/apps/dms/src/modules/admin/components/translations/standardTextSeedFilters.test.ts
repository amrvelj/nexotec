import { describe, expect, it } from 'vitest'
import type { StandardTextSeedGroup } from '../../../../api/types'
import { buildStandardTextSeedFilterFields, filterStandardTextSeeds } from './standardTextSeedFilters'

// KAN-1207: «Zuletzt geändert» — the latest change to any language of a template, an instant — filters by the
// calendar day it falls on in Europe/Zurich, the day its cell shows there (ADR-389).

const t = (key: string) => key
const fields = buildStandardTextSeedFilterFields(t)
const seed = (language: string, updatedAt: string) =>
  ({ id: language, language, title: 't', body: 'b', shippedTitle: 't', shippedBody: 'b', edited: false, active: true, version: 1, updatedAt, updatedBy: null }) as never
const group = (stamps: Partial<Record<'de' | 'fr' | 'it' | 'en', string>>): StandardTextSeedGroup =>
  ({
    code: 'offer.intro', category: 'document', appliesTo: 'offer', slot: 'intro',
    de: stamps.de ? seed('de', stamps.de) : null, fr: stamps.fr ? seed('fr', stamps.fr) : null,
    it: stamps.it ? seed('it', stamps.it) : null, en: stamps.en ? seed('en', stamps.en) : null,
  }) as StandardTextSeedGroup
const day = (condition: 'onOrAfter' | 'onOrBefore', value: string) => [{ id: 'p', fieldId: 'updatedAt', type: 'date' as const, condition, value }]

describe('filterStandardTextSeeds — «Zuletzt geändert» by its day in Europe/Zurich', () => {
  it('an instant just before midnight UTC is the next day in Zurich (winter, UTC+1); the latest language counts', () => {
    // 23:30 UTC on 11 March is 00:30 on 12 March in Zurich.
    const late = group({ de: '2026-01-01T10:00:00Z', it: '2026-03-11T23:30:00Z' })
    expect(filterStandardTextSeeds([late], day('onOrAfter', '2026-03-12'), fields, t, 'de-CH')).toEqual([late])
    expect(filterStandardTextSeeds([late], day('onOrBefore', '2026-03-11'), fields, t, 'de-CH')).toEqual([])
  })

  it('a summer instant uses Zurich summer time (UTC+2)', () => {
    // 22:30 UTC on 1 July is 00:30 on 2 July in Zurich.
    const summer = group({ de: '2026-07-01T22:30:00Z' })
    expect(filterStandardTextSeeds([summer], day('onOrAfter', '2026-07-02'), fields, t, 'de-CH')).toEqual([summer])
    expect(filterStandardTextSeeds([summer], day('onOrBefore', '2026-07-01'), fields, t, 'de-CH')).toEqual([])
  })
})
