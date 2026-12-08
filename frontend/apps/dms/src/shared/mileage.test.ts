import { describe, expect, it } from 'vitest'
import { isBelowLastKnown, lastKnownReading, parseMileage } from './mileage'

// KAN-950 (Anto, 2026-12-03): a mileage is a whole number of kilometres from 0 — a minus sign or
// a decimal is refused, never stripped; Swiss thousands separators and a trailing «km» are fine.
describe('parseMileage', () => {
  it.each([
    ['', { kind: 'empty' }],
    ['   ', { kind: 'empty' }],
    ['0', { kind: 'km', km: 0 }],
    ['48500', { kind: 'km', km: 48500 }],
    ["48'500", { kind: 'km', km: 48500 }],
    ['48’500 km', { kind: 'km', km: 48500 }],
    ['48 500', { kind: 'km', km: 48500 }],
    ['9999999', { kind: 'km', km: 9999999 }],
    ['10000000', { kind: 'tooHigh' }],
    ['-5', { kind: 'invalid' }],
    ['5-', { kind: 'invalid' }],
    ['12.5', { kind: 'invalid' }],
    ['12,5', { kind: 'invalid' }],
    ['1e3', { kind: 'invalid' }],
    ['abc', { kind: 'invalid' }],
  ])('%j', (text, expected) => {
    expect(parseMileage(text)).toEqual(expected)
  })
})

describe('isBelowLastKnown', () => {
  it('is below only for a value lower than a known reading', () => {
    expect(isBelowLastKnown(100, 200)).toBe(true)
    expect(isBelowLastKnown(200, 200)).toBe(false)
    expect(isBelowLastKnown(100, null)).toBe(false)
    expect(isBelowLastKnown(null, 200)).toBe(false)
  })
})

describe('lastKnownReading', () => {
  it('is the latest by reading date, not the highest; ties go to the later record', () => {
    expect(lastKnownReading([])).toBeNull()
    expect(
      lastKnownReading([
        { id: 'a', value: 30000, readingDate: '2025-01-01' },
        { id: 'b', value: 12500, readingDate: '2026-03-05' },
        { id: 'c', value: 12000, readingDate: '2026-03-05' },
      ]),
    ).toBe(12000)
  })
})
