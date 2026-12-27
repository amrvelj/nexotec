import { describe, expect, it } from 'vitest'
import type { UiTranslationKeyRead } from '../../../../api/types'
import { buildUiStringFilterFields, filterUiStrings, serverNarrowing } from './uiStringFilters'

// KAN-1207 (ADR-430): «Zuletzt geändert» — the latest change to any language, an instant — filters by the calendar
// day it falls on in Europe/Zurich, the day its cell shows there (ADR-389); and what the server is asked to narrow
// first follows the predicates exactly.

const fields = buildUiStringFilterFields((key) => key, ['common'])
const value = (language: string, updatedAt: string) =>
  ({ namespace: 'common', key: 'save', language, value: 'v', seedValue: 'v', source: 'bundle_seed', version: 1, updatedAt }) as never
const item = (stamps: Partial<Record<'de' | 'fr' | 'it' | 'en', string>>): UiTranslationKeyRead =>
  ({
    namespace: 'common', key: 'save',
    de: stamps.de ? value('de', stamps.de) : null, fr: stamps.fr ? value('fr', stamps.fr) : null,
    it: stamps.it ? value('it', stamps.it) : null, en: stamps.en ? value('en', stamps.en) : null,
  }) as UiTranslationKeyRead
const day = (condition: 'onOrAfter' | 'onOrBefore', valueOf: string) => [{ id: 'p', fieldId: 'updatedAt', type: 'date' as const, condition, value: valueOf }]

describe('filterUiStrings — «Zuletzt geändert» by its day in Europe/Zurich', () => {
  it('an instant just before midnight UTC is the next day in Zurich (winter, UTC+1); the latest language counts', () => {
    // 23:30 UTC on 11 March is 00:30 on 12 March in Zurich.
    const late = item({ de: '2026-01-01T10:00:00Z', fr: '2026-03-11T23:30:00Z' })
    expect(filterUiStrings([late], day('onOrAfter', '2026-03-12'), fields, 'de-CH')).toEqual([late])
    expect(filterUiStrings([late], day('onOrBefore', '2026-03-11'), fields, 'de-CH')).toEqual([])
  })

  it('a summer instant uses Zurich summer time (UTC+2)', () => {
    // 22:30 UTC on 1 July is 00:30 on 2 July in Zurich.
    const summer = item({ de: '2026-07-01T22:30:00Z' })
    expect(filterUiStrings([summer], day('onOrAfter', '2026-07-02'), fields, 'de-CH')).toEqual([summer])
    expect(filterUiStrings([summer], day('onOrBefore', '2026-07-01'), fields, 'de-CH')).toEqual([])
  })
})

describe('serverNarrowing — what the endpoint may narrow first', () => {
  const p = (fieldId: string, condition: string, valueOf: string) => ({ id: fieldId, fieldId, type: 'select' as const, condition, value: valueOf }) as never
  it('sends an area only for «ist», and «bearbeitet» for «ist ja» or «ist nicht nein»', () => {
    expect(serverNarrowing([p('namespace', 'is', 'common'), p('edited', 'is', 'yes')], false)).toEqual({ namespace: 'common', edited: true })
    expect(serverNarrowing([p('edited', 'isNot', 'no')], false)).toEqual({ namespace: null, edited: true })
  })
  it('leaves to the browser what the endpoint cannot apply: an excluded area, «nicht bearbeitet»', () => {
    expect(serverNarrowing([p('namespace', 'isNot', 'common'), p('edited', 'is', 'no')], false)).toEqual({ namespace: null, edited: false })
    expect(serverNarrowing([], false)).toEqual({ namespace: null, edited: false })
  })
  it('with a search, leaves «Bearbeitet» to the browser: the endpoint asks the search and «bearbeitet» of one row', () => {
    expect(serverNarrowing([p('namespace', 'is', 'common'), p('edited', 'is', 'yes')], true)).toEqual({ namespace: 'common', edited: false })
  })
})
