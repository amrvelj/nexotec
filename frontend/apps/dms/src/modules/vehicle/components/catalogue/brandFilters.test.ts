import { describe, expect, it } from 'vitest'
import type { BrandRead } from '../../../../api/types'
import { buildBrandFilterFields, filterBrands } from './brandFilters'

// KAN-1207: «Geändert» and «Erfasst» are instants; they filter by the calendar day each falls on in Europe/Zurich,
// the day the cell shows there (ADR-389).

const fields = buildBrandFilterFields((key) => key)
const brand = (stamp: string): BrandRead => ({ id: 'b-1', code: 'vw', displayName: 'Volkswagen', version: 1, createdAt: stamp, updatedAt: stamp }) as BrandRead
const day = (fieldId: 'updatedAt' | 'createdAt', condition: 'onOrAfter' | 'onOrBefore', value: string) => [{ id: 'p', fieldId, type: 'date' as const, condition, value }]

describe('filterBrands — the two stamps by their day in Europe/Zurich', () => {
  it('an instant just before midnight UTC is the next day in Zurich (winter, UTC+1)', () => {
    // 23:30 UTC on 11 March is 00:30 on 12 March in Zurich.
    const late = brand('2026-03-11T23:30:00Z')
    for (const fieldId of ['updatedAt', 'createdAt'] as const) {
      expect(filterBrands([late], day(fieldId, 'onOrAfter', '2026-03-12'), fields, 'de-CH')).toEqual([late])
      expect(filterBrands([late], day(fieldId, 'onOrBefore', '2026-03-11'), fields, 'de-CH')).toEqual([])
    }
  })

  it('a summer instant uses Zurich summer time (UTC+2)', () => {
    // 22:30 UTC on 1 July is 00:30 on 2 July in Zurich.
    const summer = brand('2026-07-01T22:30:00Z')
    for (const fieldId of ['updatedAt', 'createdAt'] as const) {
      expect(filterBrands([summer], day(fieldId, 'onOrAfter', '2026-07-02'), fields, 'de-CH')).toEqual([summer])
      expect(filterBrands([summer], day(fieldId, 'onOrBefore', '2026-07-01'), fields, 'de-CH')).toEqual([])
    }
  })
})
