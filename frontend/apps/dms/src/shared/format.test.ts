import { afterAll, beforeAll, describe, expect, it } from 'vitest'
import { calendarWeek, formatCurrencyChf, formatDate, formatDateOnly, formatDateTime, formatHoursMinutes, formatNumber, formatStammnummer, todayLocalIsoDate } from './format'

// First real test in this workspace — establishes the vitest lane (WP-1,
// Gap G-14b). Exercises FR-13's fixed Swiss dd.MM.yyyy convention, which is
// exactly the kind of formatting rule a refactor could silently break
// without a test noticing.
// 12:00 UTC, not midnight — stays on the same calendar date in every
// real-world timezone offset (-12..+14), so this test doesn't depend on
// the timezone the test runner happens to be in.
const NOON_UTC = '2026-03-05T12:00:00Z'

describe('formatDate', () => {
  it('renders dd.MM.yyyy for the default de-CH locale', () => {
    expect(formatDate(NOON_UTC)).toBe('05.03.2026')
  })

  it('respects an explicit locale tag', () => {
    expect(formatDate(NOON_UTC, 'en-CH')).toBe('05.03.2026')
  })
})

// KAN-180 — a date-only value ('1980-05-01', what the backend's
// date.isoformat() writes) names a calendar day, not an instant.
// `new Date('1980-05-01')` is UTC midnight, which formatDate renders as the
// day before anywhere west of Greenwich.
describe('formatDateOnly', () => {
  let tz: string | undefined
  beforeAll(() => {
    tz = process.env.TZ
    process.env.TZ = 'Pacific/Honolulu'
  })
  afterAll(() => {
    if (tz === undefined) delete process.env.TZ
    else process.env.TZ = tz
  })

  it('renders the recorded day as dd.MM.yyyy in a zone west of Greenwich', () => {
    expect(formatDateOnly('1980-05-01')).toBe('01.05.1980')
    expect(formatDateOnly('1980-05-01', 'fr-CH')).toBe('01.05.1980')
    // The naive path shifts the day: that is what this helper exists to avoid.
    expect(formatDate('1980-05-01')).toBe('30.04.1980')
  })
})

describe('formatDateTime', () => {
  it('appends hour:minute after the dd.MM.yyyy date', () => {
    expect(formatDateTime(NOON_UTC)).toMatch(/^05\.03\.2026 \d{2}:\d{2}$/)
  })
})

describe('formatNumber', () => {
  it('groups thousands with the ASCII apostrophe (U+0027), not a typographic one', () => {
    const result = formatNumber(12482)
    expect(result).toBe("12'482")
    expect(result).not.toContain('’') // the typographic apostrophe Intl can emit elsewhere
  })

  it('always uses a period decimal separator, matching every PDF this app renders', () => {
    // fr-CH's own Intl data uses a comma here — this function pins to
    // de-CH internally specifically so a French UI user sees the same
    // decimal mark as the WeasyPrint-rendered document for the same figure.
    expect(formatNumber(1234.5)).toBe("1'234.5")
  })

  it("does not depend on the runtime's CLDR grouping separator (KAN-156)", () => {
    // ICU 77 / CLDR 46+ formats de-CH grouping as U+2019; older builds as
    // U+0027. Emulate the newer data on both of Intl's entry points, so this
    // fails on any runtime if the separator is ever taken from Intl.
    const proto = Intl.NumberFormat.prototype
    const formatDescriptor = Object.getOwnPropertyDescriptor(proto, 'format')!
    const originalFormatToParts = proto.formatToParts
    const typographicParts = function (this: Intl.NumberFormat, value: number) {
      return originalFormatToParts.call(this, value).map((part) => (part.type === 'group' ? { ...part, value: '’' } : part))
    }
    proto.formatToParts = typographicParts
    Object.defineProperty(proto, 'format', {
      configurable: true,
      get(this: Intl.NumberFormat) {
        return (value: number) => typographicParts.call(this, value).map((part) => part.value).join('')
      },
    })
    try {
      expect(formatNumber(1234567)).toBe("1'234'567")
      expect(formatCurrencyChf(12500)).toBe("CHF 12'500.00")
    } finally {
      Object.defineProperty(proto, 'format', formatDescriptor)
      proto.formatToParts = originalFormatToParts
    }
  })
})

describe('formatCurrencyChf', () => {
  it('renders two decimals with the CHF prefix and apostrophe grouping', () => {
    expect(formatCurrencyChf(12500)).toBe("CHF 12'500.00")
  })

  it('rounds to the nearest centime', () => {
    expect(formatCurrencyChf(12500.005)).toBe("CHF 12'500.01")
  })

  it('uses the real minus sign (U+2212), not a hyphen, for a negative amount', () => {
    const result = formatCurrencyChf(-42.5)
    expect(result).toBe('− CHF 42.50')
    expect(result.startsWith('-')).toBe(false)
  })
})

describe('todayLocalIsoDate (KAN-358)', () => {
  it('names the local calendar day, zero-padded', () => {
    expect(todayLocalIsoDate(new Date(2027, 0, 1, 0, 30))).toBe('2027-01-01')
    expect(todayLocalIsoDate(new Date(2026, 9, 5, 23, 59))).toBe('2026-10-05')
  })
})

describe('formatStammnummer (KAN-919)', () => {
  it('writes nine digits as 123.456.789 and leaves anything else as stored', () => {
    expect(formatStammnummer('900911001')).toBe('900.911.001')
    expect(formatStammnummer('900.911.001')).toBe('900.911.001')
    expect(formatStammnummer('12345')).toBe('12345')
  })
})

describe('calendarWeek (KAN-1265 PR 9a: «Liefertermin KW 4»)', () => {
  const IN_2026 = new Date(2026, 11, 24)
  const IN_2027 = new Date(2027, 0, 10)

  it('gives the ISO week of the day', () => {
    expect(calendarWeek('2026-01-01', IN_2026)).toBe('1')
    expect(calendarWeek('2026-12-24', IN_2026)).toBe('52')
    expect(calendarWeek('2027-01-25', IN_2027)).toBe('4')
  })

  it('adds the week\'s year when it is not this year', () => {
    expect(calendarWeek('2027-01-25', IN_2026)).toBe('4/2027')
    expect(calendarWeek('2026-11-03', IN_2027)).toBe('45/2026')
  })

  it('counts a day in the week of the year it belongs to (ISO 8601), not the calendar year', () => {
    // Friday 1 January 2027 is in week 53 of 2026; Monday 29 December 2025 in week 1 of 2026.
    expect(calendarWeek('2027-01-01', IN_2026)).toBe('53')
    expect(calendarWeek('2027-01-01', IN_2027)).toBe('53/2026')
    expect(calendarWeek('2025-12-29', IN_2026)).toBe('1')
  })
})

describe('formatHoursMinutes', () => {
  it('writes working time as hours and minutes, past a day too', () => {
    expect([0, 20, 65, 1960].map(formatHoursMinutes)).toEqual(['0:00', '0:20', '1:05', '32:40'])
  })
})
