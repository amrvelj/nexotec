import { describe, expect, it } from 'vitest'
import type { FilterPredicate } from '@nexotec/ui-kit'
import gridSchemas from '../../api/gridSchemas.json'
import type { GridSchemaRead } from '../../api/types'
import { applyContactFilters, buildContactFilterFields, UNASSIGNED_ADVISOR } from './contactOptions'

// KAN-461 PR-2: the Contacts grid's filter fields come from the served schema.
const SCHEMA = gridSchemas['/v1/contacts'] as GridSchemaRead
const t = (key: string) => key
const FIELDS = buildContactFilterFields(t, SCHEMA, [{ value: 'user-7', label: 'Zora' }], [{ value: 'privat', label: 'Privat' }])

function paramsFor(predicates: FilterPredicate[]): [string, string][] {
  const params = new URLSearchParams()
  applyContactFilters(params, predicates, FIELDS)
  return [...params.entries()]
}

describe('buildContactFilterFields (KAN-461 PR-2)', () => {
  it('offers every schema field that takes a condition, the advisor and contact groups as their own selects', () => {
    const ids = FIELDS.map((f) => f.id)
    const served = SCHEMA.fields.filter((f) => f.operators.length > 0).map((f) => f.field)
    expect(ids.filter((id) => id !== 'advisor' && id !== 'contactGroups')).toEqual(served)
    expect(FIELDS.find((f) => f.id === 'advisor')?.options?.[0]?.value).toBe(UNASSIGNED_ADVISOR)
    expect(FIELDS.find((f) => f.id === 'contactGroups')?.options).toEqual([{ value: 'privat', label: 'Privat' }])
  })

  it('offers nothing before the schema has arrived', () => {
    expect(buildContactFilterFields(t, undefined, [], [])).toEqual([])
  })
})

describe('applyContactFilters (KAN-458, KAN-461 PR-2)', () => {
  // KAN-474 — every relative condition is sent as a condition (+ N), never a
  // date the browser resolved; the server resolves it in Europe/Zurich.
  it.each(['today', 'thisWeek', 'thisMonth', 'thisYear'] as const)('«%s» is the condition, for the server to resolve', (condition) => {
    expect(paramsFor([{ id: 'a', fieldId: 'updatedAt', type: 'date', condition }])).toEqual([['filter', `updatedAt:${condition}`]])
  })

  it('«in the last N days» and «more than N days ago» are the day count', () => {
    expect(paramsFor([{ id: 'a', fieldId: 'updatedAt', type: 'date', condition: 'inTheLastDays', days: 30 }])).toEqual([
      ['filter', 'updatedAt:inTheLastDays:30'],
    ])
    expect(paramsFor([{ id: 'a', fieldId: 'updatedAt', type: 'date', condition: 'moreThanDaysAgo', days: 90 }])).toEqual([
      ['filter', 'updatedAt:moreThanDaysAgo:90'],
    ])
  })

  it('a select field is a filter predicate, «ist nicht» its exclusion (KAN-476)', () => {
    expect(paramsFor([{ id: 'a', fieldId: 'language', type: 'select', condition: 'isNot', value: 'de' }])).toEqual([
      ['filter', 'language:isNot:de'],
    ])
    expect(paramsFor([{ id: 'a', fieldId: 'roles', type: 'select', condition: 'is', value: 'supplier' }])).toEqual([
      ['filter', 'roles:is:supplier'],
    ])
  })

  it('predicates on several fields are sent together', () => {
    expect(
      paramsFor([
        { id: 'a', fieldId: 'tags', type: 'text', condition: 'contains', value: 'VIP' },
        { id: 'b', fieldId: 'creditLimit', type: 'number', condition: 'atLeast', value: 5000 },
      ]),
    ).toEqual([
      ['filter', 'tags:contains:VIP'],
      ['filter', 'creditLimit:atLeast:5000.00'],
    ])
  })

  it('the advisor: one person, the unassigned queue and their exclusions (KAN-200, KAN-476)', () => {
    expect(paramsFor([{ id: 'a', fieldId: 'advisor', type: 'select', condition: 'is', value: 'user-7' }])).toEqual([['advisorUserId', 'user-7']])
    expect(paramsFor([{ id: 'a', fieldId: 'advisor', type: 'select', condition: 'isNot', value: 'user-7' }])).toEqual([
      ['advisorUserIdNot', 'user-7'],
    ])
    expect(paramsFor([{ id: 'a', fieldId: 'advisor', type: 'select', condition: 'is', value: UNASSIGNED_ADVISOR }])).toEqual([['unassigned', 'true']])
    expect(paramsFor([{ id: 'a', fieldId: 'advisor', type: 'select', condition: 'isNot', value: UNASSIGNED_ADVISOR }])).toEqual([
      ['assigned', 'true'],
    ])
  })

  it('the contact groups through their own parameters (KAN-466)', () => {
    expect(paramsFor([{ id: 'a', fieldId: 'contactGroups', type: 'select', condition: 'is', value: 'privat' }])).toEqual([['contactGroup', 'privat']])
    expect(paramsFor([{ id: 'a', fieldId: 'contactGroups', type: 'select', condition: 'isNot', value: 'privat' }])).toEqual([
      ['contactGroupNot', 'privat'],
    ])
  })
})
