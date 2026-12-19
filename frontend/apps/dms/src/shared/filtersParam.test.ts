import { describe, expect, it } from 'vitest'
import { offeredPredicates, type FilterFieldDef, type FilterPredicate } from '@nexotec/ui-kit'
import { parseFiltersParam } from './filtersParam'

// KAN-1241: the one reader of a grid's filters URL parameter (ADR-056). Every grid reads its
// filters through it, so a malformed parameter is treated alike everywhere; the grid then narrows
// what it read to the fields and conditions it offers (`offeredPredicates`, ADR-102).

const STATUS: FilterPredicate = { id: 'p1', fieldId: 'status', type: 'select', condition: 'is', value: 'open' }
const NAME: FilterPredicate = { id: 'p2', fieldId: 'name', type: 'text', condition: 'contains', value: 'Nord' }
const FIELDS: FilterFieldDef[] = [
  { id: 'status', label: 'Status', type: 'select', options: [{ value: 'open', label: 'Offen' }], conditions: ['is'] },
  { id: 'name', label: 'Name', type: 'text', conditions: ['contains'] },
]

describe('parseFiltersParam (KAN-1241)', () => {
  it('reads the predicates as the URL carries them', () => {
    expect(parseFiltersParam(JSON.stringify([STATUS, NAME]))).toEqual([STATUS, NAME])
  })

  it.each([
    ['no parameter', null],
    ['an absent parameter', undefined],
    ['an empty parameter', ''],
  ])('opens with no filters for %s', (_case, raw) => {
    expect(parseFiltersParam(raw)).toEqual([])
  })

  it.each([
    ['cut JSON', JSON.stringify([STATUS]).slice(0, 20)],
    ['not JSON at all', 'status=open'],
    ['a JSON object, not a list', JSON.stringify(STATUS)],
    ['a JSON string', JSON.stringify('status')],
    ['JSON null', 'null'],
    ['a number', '42'],
  ])('opens with no filters for malformed JSON: %s', (_case, raw) => {
    expect(parseFiltersParam(raw)).toEqual([])
  })

  it('leaves out an entry that is not a predicate and keeps the others', () => {
    const raw = JSON.stringify([null, 7, 'status', [STATUS], { fieldId: 'status' }, { ...STATUS, condition: 3 }, NAME])
    expect(parseFiltersParam(raw)).toEqual([NAME])
  })

  it('returns a predicate on an unknown field, which the grid then narrows away', () => {
    const unknownField = { ...NAME, id: 'p3', fieldId: 'tenantId' }
    const read = parseFiltersParam(JSON.stringify([STATUS, unknownField]))
    expect(read).toEqual([STATUS, unknownField])
    expect(offeredPredicates(read, FIELDS)).toEqual([STATUS])
  })

  it('returns a predicate with an unknown condition, which the grid then narrows away', () => {
    const unknownCondition = { ...NAME, condition: 'regex' }
    const read = parseFiltersParam(JSON.stringify([unknownCondition, STATUS]))
    expect(read).toEqual([unknownCondition, STATUS])
    expect(offeredPredicates(read, FIELDS)).toEqual([STATUS])
  })
})
