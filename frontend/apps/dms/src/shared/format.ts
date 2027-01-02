import { formatNumber } from '@nexotec/ui-kit'
// FR-13: "Locale formatting: dates dd.MM.yyyy" — this is a fixed Swiss
// convention shared by all four UI languages, not something that changes
// per language the way translated strings do. The `locale` param still
// takes the active de-CH/fr-CH/it-CH/en-CH tag (not hardcoded 'de-CH') so
// this stays correct if a locale's date convention ever needs to diverge.
export function formatDate(iso: string, locale = 'de-CH'): string {
  return new Intl.DateTimeFormat(locale, { day: '2-digit', month: '2-digit', year: 'numeric' }).format(new Date(iso))
}

// KAN-180 — a date-only value (`1980-05-01`, what the backend's
// `date.isoformat()` writes into an audit snapshot) names a calendar day,
// not an instant. `new Date('1980-05-01')` parses it as UTC midnight, which
// formatDate would render as the day before anywhere west of Greenwich; the
// day is read back in the zone it was parsed in.
export function formatDateOnly(isoDate: string, locale = 'de-CH'): string {
  return new Intl.DateTimeFormat(locale, { day: '2-digit', month: '2-digit', year: 'numeric', timeZone: 'UTC' }).format(
    new Date(isoDate)
  )
}

/** The characters of a date as `formatDateOnly` writes it, in each of the four languages
 * («08.09.2020», «08/09/2020»): a column that holds one is sized by it (KAN-1651). */
export const DATE_LENGTH = 10

// KAN-1265 PR 9a (Anto, 24.12.2026: a date, shown as KW) — the ISO 8601 week of a date-only
// value: «4», or «4/2027» when the week belongs to another year than today's (a delivery next
// January read in December). The week's year, not the calendar year: 1 January 2027 is in week 53
// of 2026. The word («KW», «semaine», …) is the caller's sentence.
export function calendarWeek(isoDate: string, today: Date = new Date()): string {
  const day = new Date(`${isoDate.slice(0, 10)}T00:00:00Z`)
  // The week's Thursday decides its year.
  day.setUTCDate(day.getUTCDate() + 4 - (day.getUTCDay() || 7))
  const weekYear = day.getUTCFullYear()
  const week = Math.ceil(((day.getTime() - Date.UTC(weekYear, 0, 1)) / 86_400_000 + 1) / 7)
  return weekYear === today.getFullYear() ? String(week) : `${week}/${weekYear}`
}

// KAN-358 — today's calendar day where the user sits, as the ISO date a
// date-only field stores. `new Date().toISOString().slice(0, 10)` is the UTC
// day: between midnight and 01:00 (02:00 in summer) Swiss time it is
// yesterday, so a purchase or cost recorded then would be booked a day early.
export function todayLocalIsoDate(now: Date = new Date()): string {
  const yyyy = String(now.getFullYear()).padStart(4, '0')
  const mm = String(now.getMonth() + 1).padStart(2, '0')
  const dd = String(now.getDate()).padStart(2, '0')
  return `${yyyy}-${mm}-${dd}`
}

// KAN-1214 — the UI/UX Specification's one date-and-time pattern, «dd.MM.yyyy HH:mm»
// («08.08.2026 14:41»), the same in all four UI languages (FR-13), in the browser's zone. Built
// from the date and the time, never `Intl`'s own joint: de-CH, it-CH and en-CH put a comma
// between them and fr-CH does not, so one order page read «16.12.2026, 01:51» beside the
// planner's «16.12.2026 01:51». A screen showing the Betrieb's wall clock uses `zurichDateTime`
// (planning), which writes the same pattern.
export function formatDateTime(iso: string, locale = 'de-CH'): string {
  return `${formatDate(iso, locale)} ${formatTime(iso, locale)}`
}

// KAN-221 PR-6 — a time of day within the hour (a support session's end, at
// most 60 minutes away), rendered in the browser's zone.
export function formatTime(iso: string, locale = 'de-CH'): string {
  return new Intl.DateTimeFormat(locale, { hour: '2-digit', minute: '2-digit' }).format(new Date(iso))
}

// KAN-809 — an instant as the wall-clock date and time of a named zone, whatever
// the browser's own zone: the planner shows the Betrieb's day (Europe/Zurich).
const WALL_CLOCK_FORMATS = new Map<string, Intl.DateTimeFormat>()

export function wallClockIn(instant: string | Date, timeZone: string): { date: string; time: string } {
  let format = WALL_CLOCK_FORMATS.get(timeZone)
  if (!format) {
    format = new Intl.DateTimeFormat('en-CA', {
      timeZone,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23',
    })
    WALL_CLOCK_FORMATS.set(timeZone, format)
  }
  const parts = Object.fromEntries(
    format
      .formatToParts(typeof instant === 'string' ? new Date(instant) : instant)
      .map((p) => [p.type, p.value]),
  )
  return { date: `${parts.year}-${parts.month}-${parts.day}`, time: `${parts.hour}:${parts.minute}` }
}

// KAN-809 — a calendar day written out with its weekday («Donnerstag, 26. November
// 2026»), read in the zone it was parsed in, as formatDateOnly does.
export function formatLongDateOnly(isoDate: string, locale = 'de-CH'): string {
  return new Intl.DateTimeFormat(locale, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }).format(
    new Date(isoDate)
  )
}

// WP-6c PR-12 / KAN-156: formatNumber and formatCurrencyChf, the frontend
// mirror of app.core.i18n's Swiss number formatting. Since KAN-160 their one
// implementation lives in the ui-kit (packages/ui-kit/src/format/
// swissNumber.ts, which explains why they take no locale and pin both
// separators), because the kit's DataGrid needs them too; this module
// re-exports them so every screen keeps importing its formatting from here.
export { formatCurrencyChf, formatNumber, formatSignedCurrencyChf } from '@nexotec/ui-kit'

// KAN-919 — a Swiss Stammnummer is nine digits, written 123.456.789 (as on
// the Fahrzeugausweis); anything else is shown as stored.
export function formatStammnummer(value: string): string {
  const digits = value.replace(/\./g, '')
  return /^\d{9}$/.test(digits) ? `${digits.slice(0, 3)}.${digits.slice(3, 6)}.${digits.slice(6)}` : value
}

/** The characters of a six-digit mileage as `formatKilometres` writes it («142'300 km»): a used car's
 * ordinary reading, so a column that holds one is sized by it (KAN-1806). A seven-digit one is cut. */
export const KILOMETRES_LENGTH = 10

/** KAN-924 — a distance in kilometres, with its unit: «48'500 km». Grids and
 * detail screens alike, so a mileage reads the same everywhere. */
export function formatKilometres(km: number): string {
  return `${formatNumber(km)} km`
}

/** Monday 1 to Sunday 7 of a calendar day. */
export const isoWeekday = (isoDate: string) => new Date(isoDate).getUTCDay() || 7

/** «Januar 2027» of a calendar day, lower case where the language writes months so. */
export const formatMonth = (isoDate: string, locale: string): string =>
  new Intl.DateTimeFormat(locale, { month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(isoDate))

/** KAN-1873 — the name of an ISO weekday (Monday 1 … Sunday 7): «Do», «jeu», «gio», «Thu». */
export const weekdayName = (weekday: number, locale: string, width: 'short' | 'long' = 'short'): string =>
  // 4 January 2027 is a Monday.
  new Intl.DateTimeFormat(locale, { weekday: width, timeZone: 'UTC' }).format(new Date(Date.UTC(2027, 0, 3 + weekday))).replace('.', '')

/** KAN-1872 — working time in hours and minutes: «8:10», «40:50». */
export function formatHoursMinutes(minutes: number): string {
  return `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, '0')}`
}
