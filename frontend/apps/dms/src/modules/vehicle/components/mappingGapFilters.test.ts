import { describe, expect, it } from 'vitest'
import type { FilterPredicate } from '@nexotec/ui-kit'
import type { MappingGapRead } from '../../../api/types'
import { buildMappingGapFilterFields, filterMappingGaps, searchMappingGaps } from './mappingGapFilters'

// KAN-1207: «Zuletzt gesehen» is an instant; it filters by the calendar day it falls on in Europe/Zurich (ADR-389).
// «Vorkommen» is a whole number, inclusive at both ends; the search ignores case over the four codes.

const fields = buildMappingGapFilterFields((key) => key)
const gap = (over: Partial<MappingGapRead>): MappingGapRead =>
  ({
    id: 'g-1', provider: 'auto_i_dat', vehicleKind: 'car', codeGroup: 'fuel', providerCode: 'XZ', occurrences: 12,
    firstSeenAt: '2026-01-02T12:00:00Z', lastSeenAt: '2026-03-07T12:00:00Z', resolved: false, resolvedAt: null, resolvedValueCode: null,
    ...over,
  }) as MappingGapRead
const seen = (condition: 'onOrAfter' | 'onOrBefore', value: string): FilterPredicate[] => [{ id: 'p', fieldId: 'lastSeenAt', type: 'date', condition, value }]

describe('filterMappingGaps', () => {
  it('the last sighting by its Zurich day: just before midnight UTC is the next day (winter, UTC+1)', () => {
    const late = gap({ lastSeenAt: '2026-03-11T23:30:00Z' })
    expect(filterMappingGaps([late], seen('onOrAfter', '2026-03-12'), fields, 'de-CH')).toEqual([late])
    expect(filterMappingGaps([late], seen('onOrBefore', '2026-03-11'), fields, 'de-CH')).toEqual([])
  })

  it('in summer by Zurich summer time (UTC+2)', () => {
    const summer = gap({ lastSeenAt: '2026-07-01T22:30:00Z' })
    expect(filterMappingGaps([summer], seen('onOrAfter', '2026-07-02'), fields, 'de-CH')).toEqual([summer])
    expect(filterMappingGaps([summer], seen('onOrBefore', '2026-07-01'), fields, 'de-CH')).toEqual([])
  })

  it('«Vorkommen» between two counts keeps both ends', () => {
    const rows = [gap({ id: 'a', occurrences: 5 }), gap({ id: 'b', occurrences: 10 }), gap({ id: 'c', occurrences: 11 })]
    const between: FilterPredicate[] = [{ id: 'p', fieldId: 'occurrences', type: 'number', condition: 'between', value: 5, valueTo: 10 }]
    expect(filterMappingGaps(rows, between, fields, 'de-CH').map((g) => g.id)).toEqual(['a', 'b'])
  })
})

describe('searchMappingGaps', () => {
  it('ignores case, over the provider, its code and the code group — not the vehicle kind', () => {
    const rows = [gap({ id: 'a', providerCode: 'XZ' }), gap({ id: 'b', providerCode: 'q7', codeGroup: 'colour_area' }), gap({ id: 'c', providerCode: 'k', vehicleKind: 'motorcycle' })]
    expect(searchMappingGaps(rows, 'xz').map((g) => g.id)).toEqual(['a'])
    expect(searchMappingGaps(rows, 'COLOUR').map((g) => g.id)).toEqual(['b'])
    expect(searchMappingGaps(rows, 'motor').map((g) => g.id)).toEqual([])
    expect(searchMappingGaps(rows, '  ').map((g) => g.id)).toEqual(['a', 'b', 'c'])
  })
})
