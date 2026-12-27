import { describe, expect, it } from 'vitest'
import type { FilterPredicate } from '@nexotec/ui-kit'
import type { ExportRead } from '../../../../api/types'
import { buildExportFilterFields, filterExports } from './exportFilters'

// KAN-1207: the exports' four stamps filter by the calendar day each falls on in Europe/Zurich (ADR-389); «Download
// bis» only while the export is ready, as its cell shows it.

const fields = buildExportFilterFields((key) => key, true)
const row = (over: Partial<ExportRead>): ExportRead =>
  ({
    id: 'e-1', dealershipId: 'd-1', kind: 'self_service', status: 'ready', requestedBy: 'u-1', reason: null, version: 1, byteSize: 1000,
    createdAt: '2026-03-01T12:00:00Z', producedAt: '2026-03-01T12:00:00Z', downloadExpiresAt: '2026-03-08T12:00:00Z',
    acknowledgedAt: null, acknowledgedBy: null, expiredAt: null, failureReason: null,
    ...over,
  }) as ExportRead
const day = (fieldId: string, condition: 'onOrAfter' | 'onOrBefore', value: string): FilterPredicate[] => [{ id: 'p', fieldId, type: 'date', condition, value }]
const STAMPS = ['createdAt', 'producedAt', 'downloadExpiresAt', 'acknowledgedAt'] as const

describe('filterExports — the stamps by their day in Europe/Zurich', () => {
  it('an instant just before midnight UTC is the next day in Zurich (winter, UTC+1)', () => {
    for (const fieldId of STAMPS) {
      // 23:30 UTC on 11 March is 00:30 on 12 March in Zurich.
      const late = row({ [fieldId]: '2026-03-11T23:30:00Z' })
      expect(filterExports([late], day(fieldId, 'onOrAfter', '2026-03-12'), fields, 'de-CH'), fieldId).toEqual([late])
      expect(filterExports([late], day(fieldId, 'onOrBefore', '2026-03-11'), fields, 'de-CH'), fieldId).toEqual([])
    }
  })

  it('a summer instant uses Zurich summer time (UTC+2)', () => {
    for (const fieldId of STAMPS) {
      // 22:30 UTC on 1 July is 00:30 on 2 July in Zurich.
      const summer = row({ [fieldId]: '2026-07-01T22:30:00Z' })
      expect(filterExports([summer], day(fieldId, 'onOrAfter', '2026-07-02'), fields, 'de-CH'), fieldId).toEqual([summer])
      expect(filterExports([summer], day(fieldId, 'onOrBefore', '2026-07-01'), fields, 'de-CH'), fieldId).toEqual([])
    }
  })

  it('«Download bis» holds a day only while the export is ready — an expired one shows «—» and passes no bound', () => {
    const expired = row({ status: 'expired', downloadExpiresAt: '2026-03-08T12:00:00Z' })
    expect(filterExports([expired], day('downloadExpiresAt', 'onOrAfter', '2026-03-01'), fields, 'de-CH')).toEqual([])
    expect(filterExports([row({})], day('downloadExpiresAt', 'onOrAfter', '2026-03-01'), fields, 'de-CH')).toHaveLength(1)
  })
})

describe('filterExports — «Grösse» in megabytes, as the cell shows it', () => {
  it('«mindestens 2» keeps a 2.3 MB export and drops a 1.8 MB one — never bytes', () => {
    const big = row({ id: 'big', byteSize: 2_412_000 })
    const small = row({ id: 'small', byteSize: 1_904_000 })
    const atLeast: FilterPredicate[] = [{ id: 'p', fieldId: 'byteSize', type: 'number', condition: 'atLeast', value: 2 }]
    expect(filterExports([big, small], atLeast, fields, 'de-CH').map((r) => r.id)).toEqual(['big'])
  })

  it('reads the size as the cell rounds it: 2.3 is «zwischen 2.3 und 2.3»', () => {
    const big = row({ byteSize: 2_412_000 })
    const between: FilterPredicate[] = [{ id: 'p', fieldId: 'byteSize', type: 'number', condition: 'between', value: 2.3, valueTo: 2.3 }]
    expect(filterExports([big], between, fields, 'de-CH')).toHaveLength(1)
  })
})
