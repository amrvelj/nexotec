import { describe, expect, it } from 'vitest'
import { location } from '../../../../test/fixtures'
import { buildLocationFilterFields, filterLocations, geoText } from './locationOptions'

// KAN-1207: Standorte filters «Geändert» — an instant — by the calendar day it falls on in Europe/Zurich, the
// day its cell shows there (ADR-389); the two validity days are date-only and their own day.

const fields = buildLocationFilterFields((key) => key)
const shown = { types: () => '', address: () => '', geo: geoText, holidayCalendar: () => '', letterhead: () => null }
const day = (condition: 'onOrAfter' | 'onOrBefore', value: string) => [{ id: 'p', fieldId: 'updatedAt', type: 'date' as const, condition, value }]

describe('filterLocations — «Geändert» by its day in Europe/Zurich', () => {
  // 23:30 UTC on 11 March is 00:30 on 12 March in Zurich (CET, UTC+1).
  const lateNight = location({ id: 'l-1', updatedAt: '2026-03-11T23:30:00Z' })

  it('an instant just before midnight UTC is the next day in Zurich', () => {
    expect(filterLocations([lateNight], day('onOrAfter', '2026-03-12'), fields, shown, 'de-CH')).toEqual([lateNight])
    expect(filterLocations([lateNight], day('onOrBefore', '2026-03-11'), fields, shown, 'de-CH')).toEqual([])
  })

  it('a summer instant uses Zurich summer time (UTC+2)', () => {
    const summer = location({ id: 'l-2', updatedAt: '2026-07-01T22:30:00Z' }) // 00:30 on 2 July in Zurich
    expect(filterLocations([summer], day('onOrAfter', '2026-07-02'), fields, shown, 'de-CH')).toEqual([summer])
  })
})

describe('geoText', () => {
  it('is the cell\'s text, or none without both coordinates', () => {
    expect(geoText(location({ geoLat: 47.3769, geoLng: 8.5417 }))).toBe('47.376900, 8.541700')
    expect(geoText(location({ geoLat: null, geoLng: 8.5 }))).toBeNull()
  })
})
