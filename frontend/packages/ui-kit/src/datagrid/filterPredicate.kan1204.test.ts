import { describe, expect, it } from 'vitest'
import {
  builderConditionsForField,
  conditionsForField,
  describePredicate,
  hasCompleteValue,
  isEditorOnlyCondition,
  MAX_SET_VALUES,
  MAX_TEXT_FILTER_LENGTH,
  offeredPredicates,
  type FilterFieldDef,
  type FilterPredicate,
} from './filterPredicate'
import { FR_CONDITION_LABELS } from '../test/frenchLabels'

// KAN-1204 (UIR-01 PR 3a; ADR-377 (3), ADR-397): the one filter of a field may be a set of values
// (`in`), both bounds of a date (`atLeast` / `atMost` / `between`, calendar days) or «Nur leere»
// (`isEmpty`, no value). The kit carries them for the one filter editor; the older Filter Builder
// neither offers nor edits them.

const STATUS: FilterFieldDef = {
  id: 'status', label: 'Statut', type: 'select', conditions: ['is', 'isNot', 'in'],
  options: [{ value: 'new', label: 'Neuf' }, { value: 'used', label: 'Occasion' }, { value: 'demo', label: 'Démo' }],
}
const PLACE: FilterFieldDef = { id: 'place', label: 'Site', type: 'text', conditions: ['contains', 'in'] }
const BOUGHT: FilterFieldDef = {
  id: 'bought', label: 'Acheté', type: 'date', conditions: ['inTheLastDays', 'on', 'atLeast', 'atMost', 'between', 'isEmpty'],
}
const KM: FilterFieldDef = { id: 'km', label: 'km', type: 'number', conditions: ['atLeast', 'between', 'isEmpty'] }

const p = (fieldId: string, type: FilterPredicate['type'], condition: string, rest: Partial<FilterPredicate> = {}): FilterPredicate => ({
  id: `${fieldId}:${condition}`, fieldId, type, condition, ...rest,
})

describe('the conditions ADR-377 adds (KAN-1204)', () => {
  it('a field offers them where it lists them', () => {
    expect(conditionsForField(STATUS)).toEqual(['is', 'isNot', 'in'])
    expect(conditionsForField(PLACE)).toEqual(['contains', 'in'])
    expect(conditionsForField(BOUGHT)).toEqual(['inTheLastDays', 'on', 'atLeast', 'atMost', 'between', 'isEmpty'])
    expect(conditionsForField(KM)).toEqual(['atLeast', 'between', 'isEmpty'])
  })

  it('the older Filter Builder offers none of them, but a number keeps its bounds', () => {
    expect(builderConditionsForField(STATUS)).toEqual(['is', 'isNot'])
    expect(builderConditionsForField(PLACE)).toEqual(['contains'])
    expect(builderConditionsForField(BOUGHT)).toEqual(['inTheLastDays', 'on'])
    expect(builderConditionsForField(KM)).toEqual(['atLeast', 'between'])
    expect(isEditorOnlyCondition('number', 'between')).toBe(false)
    expect(isEditorOnlyCondition('date', 'between')).toBe(true)
  })

  it('a set holds one to MAX_SET_VALUES distinct values, none empty', () => {
    expect(hasCompleteValue(p('place', 'text', 'in', { values: ['Zurich', 'Halle 2, Nord'] }))).toBe(true)
    expect(hasCompleteValue(p('place', 'text', 'in', { values: [] }))).toBe(false)
    expect(hasCompleteValue(p('place', 'text', 'in', { values: ['a', ''] }))).toBe(false)
    expect(hasCompleteValue(p('place', 'text', 'in', { values: ['a', 'a'] }))).toBe(false)
    expect(hasCompleteValue(p('place', 'text', 'in', { value: 'a' }))).toBe(false)
    expect(hasCompleteValue(p('place', 'text', 'in', { values: ['x'.repeat(MAX_TEXT_FILTER_LENGTH)] }))).toBe(true)
    expect(hasCompleteValue(p('place', 'text', 'in', { values: ['x'.repeat(MAX_TEXT_FILTER_LENGTH + 1)] }))).toBe(false)
    const many = Array.from({ length: MAX_SET_VALUES + 1 }, (_, i) => `v${i}`)
    expect(hasCompleteValue(p('place', 'text', 'in', { values: many.slice(0, MAX_SET_VALUES) }))).toBe(true)
    expect(hasCompleteValue(p('place', 'text', 'in', { values: many }))).toBe(false)
  })

  it("a date's bounds are real calendar days, the first not after the last", () => {
    expect(hasCompleteValue(p('bought', 'date', 'atLeast', { value: '2026-03-01' }))).toBe(true)
    expect(hasCompleteValue(p('bought', 'date', 'atMost', { value: '2026-02-30' }))).toBe(false)
    expect(hasCompleteValue(p('bought', 'date', 'between', { value: '2026-03-01', valueTo: '2026-03-31' }))).toBe(true)
    expect(hasCompleteValue(p('bought', 'date', 'between', { value: '2026-03-01', valueTo: '2026-03-01' }))).toBe(true)
    expect(hasCompleteValue(p('bought', 'date', 'between', { value: '2026-04-01', valueTo: '2026-03-31' }))).toBe(false)
    expect(hasCompleteValue(p('bought', 'date', 'between', { value: '2026-03-01' }))).toBe(false)
    expect(hasCompleteValue(p('bought', 'date', 'isEmpty'))).toBe(true)
  })

  it('a link or a view holding an incomplete one is narrowed away (ADR-102 (1))', () => {
    const fromUrl = [
      p('status', 'select', 'in', { values: [] }),
      p('bought', 'date', 'between', { value: '2026-03-31', valueTo: '2026-03-01' }),
      p('km', 'number', 'isEmpty'),
      p('place', 'text', 'isEmpty'),
    ]
    expect(offeredPredicates(fromUrl, [STATUS, PLACE, BOUGHT, KM]).map((x) => x.id)).toEqual(['km:isEmpty'])
    // A select's set names only the field's own codes (the endpoint would refuse another).
    const codes = (values: string[]) => offeredPredicates([p('status', 'select', 'in', { values })], [STATUS]).length
    expect(codes(['new', 'demo'])).toBe(1)
    expect(codes(['new', 'scrapped'])).toBe(0)
  })

  it('their saved text: the labels ticked, more than two counted, both days, «vide»', () => {
    const say = (predicate: FilterPredicate, field: FilterFieldDef) => describePredicate(predicate, field, FR_CONDITION_LABELS)
    expect(say(p('status', 'select', 'in', { values: ['new', 'used'] }), STATUS)).toBe('Statut : Neuf, Occasion')
    expect(say(p('status', 'select', 'in', { values: ['new', 'used', 'demo'] }), STATUS)).toBe('Statut : 3 sélectionnées')
    expect(say(p('place', 'text', 'in', { values: ['Halle 2, Nord'] }), PLACE)).toBe('Site : Halle 2, Nord')
    expect(say(p('bought', 'date', 'atLeast', { value: '2026-03-01' }), BOUGHT)).toBe('Acheté : au moins 01.03.2026')
    expect(say(p('bought', 'date', 'between', { value: '2026-03-01', valueTo: '2026-03-31' }), BOUGHT)).toBe(
      'Acheté : entre 01.03.2026 – 31.03.2026',
    )
    expect(say(p('km', 'number', 'isEmpty'), KM)).toBe('km : vide')
    expect(say(p('km', 'number', 'between', { value: 10000, valueTo: 25000 }), KM)).toBe("km : entre 10'000 – 25'000")
    // An older condition reads as before, a value missing from a hand-edited link included.
    expect(say(p('place', 'text', 'contains', { value: null as unknown as string }), PLACE)).toBe('Site : contient ')
  })
})
