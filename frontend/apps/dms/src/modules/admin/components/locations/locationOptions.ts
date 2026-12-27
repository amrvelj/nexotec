import type { TFunction } from 'i18next'
import { type BrowserFilterValue, type FilterFieldDef, type FilterPredicate, filterRowsInBrowser } from '@nexotec/ui-kit'
import { wallClockIn } from '../../../../shared/format'
import type { HolidayCalendarRead, HolidayDateRead, LocationDepartment, LocationRead, LocationType } from '../../../../api/types'
import type { SupportedLanguage } from '../../../../i18n'

/** KAN-204 — TanStack Query keys of the Locations screens. */
export const locationsKey = (dealershipId: string) => ['dealership', dealershipId, 'locations'] as const
export const locationKey = (dealershipId: string, locationId: string) => ['dealership', dealershipId, 'locations', locationId] as const
export const openingHoursKey = (dealershipId: string, locationId: string) => [...locationKey(dealershipId, locationId), 'opening-hours'] as const
export const closuresKey = (dealershipId: string, locationId: string) => [...locationKey(dealershipId, locationId), 'closures'] as const
export const holidayCalendarsKey = ['holiday-calendars'] as const
export const holidayDatesKey = (calendarId: string, year: number) => ['holiday-calendars', calendarId, 'dates', year] as const

export const LOCATION_TYPES: LocationType[] = ['showroom', 'workshop', 'body_shop', 'parts_warehouse', 'storage', 'admin']
export const DEPARTMENTS: LocationDepartment[] = ['sales', 'service', 'parts']
/** ISO weekdays, 1 = Monday … 7 = Sunday (the API's numbering). */
export const WEEKDAYS = [1, 2, 3, 4, 5, 6, 7] as const

export const locationTypeOptions = (t: TFunction) => LOCATION_TYPES.map((value) => ({ value, label: t(`locations.types.${value}`) }))

/** A calendar's or a holiday's label in the UI language (reference data is translated by us, ADR-044). */
export function labelIn(row: { labelDe: string; labelFr: string; labelIt: string; labelEn: string }, language: string): string {
  switch (language as SupportedLanguage) {
    case 'fr':
      return row.labelFr
    case 'it':
      return row.labelIt
    case 'en':
      return row.labelEn
    default:
      return row.labelDe
  }
}

/** The holiday-calendar picker's options, grouped by canton. */
export function calendarOptions(calendars: HolidayCalendarRead[], language: string) {
  const groups = new Map<string, { value: string; label: string }[]>()
  for (const calendar of calendars) {
    const items = groups.get(calendar.canton) ?? []
    items.push({ value: calendar.id, label: labelIn(calendar, language) })
    groups.set(calendar.canton, items)
  }
  return [...groups.entries()].map(([group, items]) => ({ group, items }))
}

export function holidayLabel(row: HolidayDateRead, language: string): string {
  return labelIn(row, language)
}

/** "Thurgauerstrasse 40, 8050 Zürich" — the parts the row has. */
export function addressLine(location: Pick<LocationRead, 'addressStreet' | 'addressHouseNumber' | 'addressPostalCode' | 'addressLocality'>): string {
  const street = [location.addressStreet, location.addressHouseNumber].filter(Boolean).join(' ')
  const locality = [location.addressPostalCode, location.addressLocality].filter(Boolean).join(' ')
  return [street, locality].filter(Boolean).join(', ')
}

/** OpenStreetMap at the pin — a link, no map tiles loaded into the app. */
export function mapUrl(lat: number, lng: number): string {
  return `https://www.openstreetmap.org/?mlat=${lat}&mlon=${lng}#map=17/${lat}/${lng}`
}

/** A Standort's coordinates as its «Koordinaten» cell shows them, and as that column filters. */
export const geoText = (location: LocationRead): string | null =>
  location.geoLat !== null && location.geoLng !== null ? `${location.geoLat.toFixed(6)}, ${location.geoLng.toFixed(6)}` : null

/** The texts a Standorte cell shows that are worked out of the row (a type's name, a calendar's label …):
 * the page knows the labels, so it hands them to the filter — a field filters what its column shows. */
export interface LocationShownText {
  types: (row: LocationRead) => string
  address: (row: LocationRead) => string
  geo: (row: LocationRead) => string | null
  holidayCalendar: (row: LocationRead) => string
  letterhead: (row: LocationRead) => string | null
}

const LOCATION_TEXT_FIELDS = [
  'name', 'code', 'types', 'address', 'canton', 'country', 'phone', 'contactPerson', 'email', 'leadEmail', 'geo', 'holidayCalendar', 'letterhead',
] as const
const LOCATION_DAY_FIELDS = ['validFrom', 'validTo', 'updatedAt'] as const

/** KAN-1207 (UIR-04): every Standorte column filters (Anto, 2026-10-26), keyed by its column id, with only the
 * conditions `filterLocations` applies: the texts as their cells show them, the days by «ab» / «bis», the
 * status by «ist» / «ist nicht». */
export function buildLocationFilterFields(t: (key: string) => string): FilterFieldDef[] {
  return [
    ...LOCATION_TEXT_FIELDS.map((id): FilterFieldDef => ({ id, label: t(`locations.columns.${id}`), type: 'text', conditions: ['contains', 'equals', 'notEquals'] })),
    ...LOCATION_DAY_FIELDS.map((id): FilterFieldDef => ({ id, label: t(`locations.columns.${id}`), type: 'date', conditions: ['onOrAfter', 'onOrBefore'] })),
    {
      id: 'status',
      label: t('locations.columns.status'),
      type: 'select',
      conditions: ['is', 'isNot'],
      options: [
        { value: 'active', label: t('locations.status.active') },
        { value: 'inactive', label: t('locations.status.inactive') },
      ],
    },
  ]
}

/** The calendar day a date cell shows (`YYYY-MM-DD`): a date-only value is its own day, an instant the day it
 * falls on in Europe/Zurich — what the kit's day bounds compare. */
function locationDay(value: string | null | undefined): string | null {
  if (!value) return null
  return /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : wallClockIn(value, 'Europe/Zurich').date
}

/** Standorte is read whole and sorted in the browser (ADR-158), so it filters there too (ADR-338): the
 * predicates `offeredPredicates` kept, applied by the kit's `filterRowsInBrowser`.
 * `architecture/grid-filters-are-applied.test.ts` runs every offered field and condition through it. */
export function filterLocations(
  rows: readonly LocationRead[],
  predicates: FilterPredicate[],
  fields: FilterFieldDef[],
  shown: LocationShownText,
  locale?: string,
): LocationRead[] {
  const read: Record<string, (row: LocationRead) => BrowserFilterValue> = {
    name: (r) => r.name,
    code: (r) => r.code,
    types: shown.types,
    address: shown.address,
    canton: (r) => r.addressCanton,
    country: (r) => r.addressCountry,
    phone: (r) => r.phone,
    contactPerson: (r) => r.contactPerson,
    email: (r) => r.email,
    leadEmail: (r) => r.leadEmail,
    geo: shown.geo,
    holidayCalendar: shown.holidayCalendar,
    letterhead: shown.letterhead,
    validFrom: (r) => locationDay(r.validFrom),
    validTo: (r) => locationDay(r.validTo),
    updatedAt: (r) => locationDay(r.updatedAt),
    status: (r) => (r.isActive ? 'active' : 'inactive'),
  }
  const offered = new Set(fields.map((field) => field.id))
  const valueOf = (row: LocationRead, fieldId: string): BrowserFilterValue => (offered.has(fieldId) && read[fieldId] ? read[fieldId](row) : undefined)
  return filterRowsInBrowser(rows, predicates, valueOf, locale)
}
