import { describe, expect, it } from 'vitest'
import type { FilterPredicate } from '@nexotec/ui-kit'
import { applyCatalogueFilters, readLegacyCataloguePredicates } from './catalogueOptions'

// KAN-458: `/catalogue/variants` bounds are inclusive (`kwMin` is ≥), so the
// grid offers «at least» / «at most» and sends «equals» as both bounds.
function paramsFor(predicate: Omit<FilterPredicate, 'id'>): Record<string, string> {
  const params = new URLSearchParams()
  applyCatalogueFilters(params, [{ id: 'p', ...predicate }])
  return Object.fromEntries(params)
}

describe('applyCatalogueFilters', () => {
  it('«kW at least 110» is kwMin=110 — 110 kW included, as the label says', () => {
    expect(paramsFor({ fieldId: 'kw', type: 'number', condition: 'atLeast', value: 110 })).toEqual({ kwMin: '110' })
  })

  it('a field the stored tree does not filter is not sent: PS, price (KAN-548), and since KAN-892 CO₂', () => {
    expect(paramsFor({ fieldId: 'ps', type: 'number', condition: 'atLeast', value: 150 })).toEqual({})
    expect(paramsFor({ fieldId: 'basePrice', type: 'number', condition: 'atMost', value: 40000 })).toEqual({})
    expect(paramsFor({ fieldId: 'co2Gkm', type: 'number', condition: 'atMost', value: 120 })).toEqual({})
    expect(paramsFor({ fieldId: 'vehicleClass', type: 'select', condition: 'is', value: 'compact' })).toEqual({})
  })

  it('«doors equals 5» is both bounds at 5', () => {
    expect(paramsFor({ fieldId: 'doors', type: 'number', condition: 'equals', value: 5 })).toEqual({
      doorsMin: '5',
      doorsMax: '5',
    })
  })

  it('a coded field is one equality value', () => {
    expect(paramsFor({ fieldId: 'fuelType', type: 'select', condition: 'is', value: 'petrol' })).toEqual({
      fuelType: 'petrol',
    })
  })

  // KAN-981: «2016–2018» is one year filter (ADR-102: a field holds one
  // filter, ranges included), and every number field takes «zwischen» too.
  it('«zwischen» is one bound each: a year range, a power range', () => {
    expect(paramsFor({ fieldId: 'year', type: 'number', condition: 'between', value: 2016, valueTo: 2018 })).toEqual({
      yearMin: '2016',
      yearMax: '2018',
    })
    expect(paramsFor({ fieldId: 'kw', type: 'number', condition: 'between', value: 100, valueTo: 150.5 })).toEqual({
      kwMin: '100',
      kwMax: '150.5',
    })
  })

  it('a typed fraction of a year keeps its meaning as an inclusive bound, sent as a whole year', () => {
    expect(paramsFor({ fieldId: 'year', type: 'number', condition: 'atLeast', value: 2019.5 })).toEqual({ yearMin: '2020' })
    expect(paramsFor({ fieldId: 'year', type: 'number', condition: 'atMost', value: 2019.5 })).toEqual({ yearMax: '2019' })
    expect(paramsFor({ fieldId: 'year', type: 'number', condition: 'equals', value: 2019.5 })).toEqual({
      yearMin: '2020',
      yearMax: '2019', // no whole year equals 2019.5: the empty range keeps nothing
    })
    expect(paramsFor({ fieldId: 'kw', type: 'number', condition: 'atLeast', value: 110.5 })).toEqual({ kwMin: '110.5' })
  })
})

describe('readLegacyCataloguePredicates', () => {
  it('reads a saved «grösser als» / «kleiner als» as the inclusive bound it was always sent as', () => {
    const read = readLegacyCataloguePredicates([
      { id: 'a', fieldId: 'kw', type: 'number', condition: 'greaterThan', value: 110 },
      { id: 'b', fieldId: 'kw', type: 'number', condition: 'lessThan', value: 220 },
      { id: 'c', fieldId: 'fuelType', type: 'select', condition: 'is', value: 'petrol' },
    ])
    expect(read.map((p) => p.condition)).toEqual(['atLeast', 'atMost', 'is'])
  })
})
