import { describe, expect, it } from 'vitest'
import type { MissingTranslationRead } from '../../../../api/types'
import { buildMissingTranslationFilterFields, filterMissingTranslations } from './missingTranslationFilters'

// KAN-1207: «Zuerst gemeldet» and «Zuletzt gemeldet» are instants; they filter by the calendar day each falls on in
// Europe/Zurich, the day the cell shows there (ADR-389).

const fields = buildMissingTranslationFilterFields((key) => key)
const report = (overrides: Partial<MissingTranslationRead>): MissingTranslationRead => ({
  key: 'common.save', language: 'fr', reportCount: 3, firstReportedAt: '2026-01-01T10:00:00Z', lastReportedAt: '2026-01-01T10:00:00Z', ...overrides,
})
const day = (fieldId: 'first' | 'last', condition: 'onOrAfter' | 'onOrBefore', value: string) => [{ id: 'p', fieldId, type: 'date' as const, condition, value }]

describe('filterMissingTranslations — the report times by their day in Europe/Zurich', () => {
  it('an instant just before midnight UTC is the next day in Zurich (winter, UTC+1)', () => {
    // 23:30 UTC on 11 March is 00:30 on 12 March in Zurich.
    const late = report({ firstReportedAt: '2026-03-11T23:30:00Z', lastReportedAt: '2026-03-11T23:30:00Z' })
    for (const fieldId of ['first', 'last'] as const) {
      expect(filterMissingTranslations([late], day(fieldId, 'onOrAfter', '2026-03-12'), fields, 'de-CH')).toEqual([late])
      expect(filterMissingTranslations([late], day(fieldId, 'onOrBefore', '2026-03-11'), fields, 'de-CH')).toEqual([])
    }
  })

  it('a summer instant uses Zurich summer time (UTC+2)', () => {
    // 22:30 UTC on 1 July is 00:30 on 2 July in Zurich.
    const summer = report({ firstReportedAt: '2026-07-01T22:30:00Z', lastReportedAt: '2026-07-01T22:30:00Z' })
    for (const fieldId of ['first', 'last'] as const) {
      expect(filterMissingTranslations([summer], day(fieldId, 'onOrAfter', '2026-07-02'), fields, 'de-CH')).toEqual([summer])
      expect(filterMissingTranslations([summer], day(fieldId, 'onOrBefore', '2026-07-01'), fields, 'de-CH')).toEqual([])
    }
  })
})
