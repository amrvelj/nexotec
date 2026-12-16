import { afterEach, describe, expect, it } from 'vitest'
import { formatDateTime } from './format'
import { zurichDateTime } from '../modules/planning'
import { clockDateTime } from '../modules/aftersales/phone/workshopTime'

// KAN-1214: the UI/UX Specification writes a date with its time as «dd.MM.yyyy HH:mm»
// («08.08.2026 14:41»), the same in all four UI languages (FR-13). `Intl` alone puts a comma
// between them in de-CH, it-CH and en-CH and none in fr-CH, so one order page showed both.
// The helpers that write a date with its time write that one pattern; the workshop's
// `clockDateTime` is the planner's `zurichDateTime` itself.

const LOCALES = ['de-CH', 'fr-CH', 'it-CH', 'en-CH']
const tz = process.env.TZ

afterEach(() => {
  process.env.TZ = tz
})

describe('one date-and-time pattern (KAN-1214)', () => {
  it('formatDateTime writes «dd.MM.yyyy HH:mm» in the browser\'s zone, in every UI language', () => {
    process.env.TZ = 'Europe/Zurich'
    for (const locale of LOCALES) expect(formatDateTime('2026-12-16T00:51:00Z', locale)).toBe('16.12.2026 01:51')
    process.env.TZ = 'Pacific/Honolulu'
    for (const locale of LOCALES) expect(formatDateTime('2026-12-16T00:51:00Z', locale)).toBe('15.12.2026 14:51')
  })

  it('the Betrieb\'s wall clock (planner, workshop) writes the same pattern, whatever the browser\'s zone', () => {
    process.env.TZ = 'Pacific/Honolulu'
    expect(zurichDateTime('2026-12-16T00:51:00Z')).toBe('16.12.2026 01:51')
    for (const locale of LOCALES) expect(clockDateTime('2026-12-16T00:51:00Z', locale)).toBe('16.12.2026 01:51')
  })
})
