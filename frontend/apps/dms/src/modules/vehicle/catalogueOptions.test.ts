import { describe, expect, it } from 'vitest'
import type { FilterPredicate } from '@nexotec/ui-kit'
import gridSchemas from '../../api/gridSchemas.json'
import type { GridSchemaRead } from '../../api/types'
import { applyCatalogueFilters, buildCatalogueFilterFields, readLegacyCataloguePredicates } from './catalogueOptions'

// KAN-461 PR-4d: the catalogue's column filters go out as the list-query layer's `filter`
// (`field:condition[:value]`) over the served schema; the production year stays the
// inclusive `yearMin` / `yearMax` (KAN-981), and a coded value is `equals` on its code.
const SCHEMA = (gridSchemas as Record<string, GridSchemaRead>)['/v1/catalogue/variants']
const FIELDS = buildCatalogueFilterFields((k) => k, SCHEMA, undefined, (_l, v) => v)

function sent(predicate: Omit<FilterPredicate, 'id'>): { filter: string[]; rest: Record<string, string> } {
  const params = new URLSearchParams()
  applyCatalogueFilters(params, [{ id: 'p', ...predicate }], FIELDS)
  const filter = params.getAll('filter')
  params.delete('filter')
  return { filter, rest: Object.fromEntries(params) }
}

describe('applyCatalogueFilters', () => {
  it('«kW at least 110» is kw:atLeast:110 — 110 kW included, as the label says', () => {
    expect(sent({ fieldId: 'kw', type: 'number', condition: 'atLeast', value: 110 })).toEqual({ filter: ['kw:atLeast:110'], rest: {} })
  })

  it('PS and the list price filter since KAN-461 PR-4d, the price in francs; CO₂ is not in the stored tree', () => {
    expect(sent({ fieldId: 'ps', type: 'number', condition: 'atLeast', value: 150 }).filter).toEqual(['ps:atLeast:150'])
    expect(sent({ fieldId: 'basePrice', type: 'number', condition: 'atMost', value: 40000 }).filter).toEqual(['basePrice:atMost:40000.00'])
    expect(sent({ fieldId: 'co2Gkm', type: 'number', condition: 'atMost', value: 120 })).toEqual({ filter: [], rest: {} })
    expect(sent({ fieldId: 'vehicleClass', type: 'select', condition: 'is', value: 'compact' })).toEqual({ filter: [], rest: {} })
  })

  it('«doors equals 5» is doors:equals:5', () => {
    expect(sent({ fieldId: 'doors', type: 'number', condition: 'equals', value: 5 }).filter).toEqual(['doors:equals:5'])
  })

  it('a coded field is one canonical value, sent as equals', () => {
    expect(sent({ fieldId: 'fuelType', type: 'select', condition: 'is', value: 'petrol' }).filter).toEqual(['fuelType:equals:petrol'])
  })

  it('a text column filters as typed: the version, the Typenschein numbers', () => {
    expect(sent({ fieldId: 'variant', type: 'text', condition: 'contains', value: 'TDI' }).filter).toEqual(['variant:contains:TDI'])
    expect(sent({ fieldId: 'typeApprovals', type: 'text', condition: 'contains', value: '1AA' }).filter).toEqual(['typeApprovals:contains:1AA'])
  })

  // KAN-981: «2016–2018» is one year filter (ADR-102: a field holds one
  // filter, ranges included), and every number field takes «zwischen» too.
  it('«zwischen» is one bound each: a year range, a power range', () => {
    expect(sent({ fieldId: 'year', type: 'number', condition: 'between', value: 2016, valueTo: 2018 })).toEqual({
      filter: [],
      rest: { yearMin: '2016', yearMax: '2018' },
    })
    expect(sent({ fieldId: 'kw', type: 'number', condition: 'between', value: 100, valueTo: 150.5 }).filter).toEqual(['kw:between:100,150.5'])
  })

  it('a typed fraction of a year keeps its meaning as an inclusive bound, sent as a whole year', () => {
    expect(sent({ fieldId: 'year', type: 'number', condition: 'atLeast', value: 2019.5 }).rest).toEqual({ yearMin: '2020' })
    expect(sent({ fieldId: 'year', type: 'number', condition: 'atMost', value: 2019.5 }).rest).toEqual({ yearMax: '2019' })
    expect(sent({ fieldId: 'year', type: 'number', condition: 'equals', value: 2019.5 }).rest).toEqual({
      yearMin: '2020',
      yearMax: '2019', // no whole year equals 2019.5: the empty range keeps nothing
    })
  })

  it('the numbers offer the four inclusive conditions, never «grösser/kleiner als» (a saved one means «mindestens»)', () => {
    for (const field of FIELDS.filter((f) => f.type === 'number')) {
      // KAN-1204 PR 3e: «Nur leere» served too where a value can be missing (Anto «A», ADR-397) —
      // «Baujahr von» since KAN-1288; never «Baujahr bis», whose empty end is «Laufend» (KAN-1257).
      const bounds = (field.conditions ?? []).filter((c) => c !== 'isEmpty')
      expect(bounds, field.id).toEqual(['equals', 'atLeast', 'atMost', 'between'])
    }
    const withEmpty = FIELDS.filter((f) => f.conditions?.includes('isEmpty')).map((f) => f.id)
    expect(withEmpty).toContain('productionFrom')
    expect(withEmpty).not.toContain('productionTo')
    expect(FIELDS.map((f) => f.id)).not.toContain('trim')
    expect(FIELDS.map((f) => f.id)).not.toContain('co2Gkm')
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
