import { describe, expect, it } from 'vitest'
import type { FilterPredicate } from '@nexotec/ui-kit'
import type { CatalogueFacetsRead } from '../../api/types'
import { applyCatalogueFilters, buildCatalogueFilterFields, readLegacyCataloguePredicates } from './catalogueOptions'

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

  it('KAN-981: the production year is yearMin/yearMax — «in 2019» both bounds, «from 2021» the lower one', () => {
    expect(paramsFor({ fieldId: 'year', type: 'number', condition: 'equals', value: 2019 })).toEqual({
      yearMin: '2019',
      yearMax: '2019',
    })
    expect(paramsFor({ fieldId: 'year', type: 'number', condition: 'atLeast', value: 2021 })).toEqual({ yearMin: '2021' })
    expect(paramsFor({ fieldId: 'year', type: 'number', condition: 'atMost', value: 2016 })).toEqual({ yearMax: '2016' })
  })

  it('a coded field is one equality value', () => {
    expect(paramsFor({ fieldId: 'fuelType', type: 'select', condition: 'is', value: 'petrol' })).toEqual({
      fuelType: 'petrol',
    })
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

describe('buildCatalogueFilterFields (KAN-981)', () => {
  it('offers year, gearbox, fuel, body and power — the year written as a year', () => {
    const facets = {
      browseAvailable: true,
      state: 'ok',
      coded: {
        fuelType: [{ valueCode: 'petrol', count: null }],
        bodyStyle: [{ valueCode: 'sedan', count: null }],
        transmission: [{ valueCode: 'automatic', count: null }],
      },
      numeric: {},
    } as unknown as CatalogueFacetsRead
    const fields = buildCatalogueFilterFields((k) => k, facets, (_l, v) => v)
    const ids = fields.map((f) => f.id)
    for (const id of ['year', 'transmission', 'fuelType', 'bodyStyle', 'kw']) expect(ids).toContain(id)
    expect(fields.find((f) => f.id === 'year')).toMatchObject({
      label: 'catalogueBrowse.filters.year',
      type: 'number',
      numberFormat: 'ungrouped',
    })
    expect(fields.find((f) => f.id === 'kw')?.numberFormat).toBe('grouped')
  })
})
