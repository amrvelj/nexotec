// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { mirrorKey } from '../../../test/SignedIn'
import { installFakeBackend } from '../../../test/fakeBackend'
import { location } from '../../../test/fixtures'
import { LocationsListPage } from './LocationsListPage'
import i18n from '../../../i18n'
import { expectRowMenuLinks } from '../../../test/rowMenuLink'

// KAN-947 (Anto, 2026-10-26: every column of every grid sorts; ADR-158): the
// Betrieb's sites are read whole, so every column of Verwaltung › Standorte
// sorts in the browser — asc, desc, then back to the API's order — with an
// empty value last in either direction and the sort in the URL.

vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize()
    return {
      getVirtualItems: () => Array.from({ length: count }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
    }
  },
}))

const GRID_STORAGE_KEY = mirrorKey('dms.preferences.grid.administration.locations.list')

const calendar = (id: string, label: string) => ({ id, code: id, canton: 'ZH', labelDe: label, labelFr: label, labelIt: label, labelEn: label, source: 'SECO', holidays: [] })
const CALENDARS = { items: [calendar('cal-a', 'Kalender A'), calendar('cal-b', 'Kalender B'), calendar('cal-c', 'Kalender C')] }

// Served in the order Chur, Aarau, Bern; every column orders them Aarau,
// Bern, Chur ascending, so each header's sort visibly reorders the rows.
const CHUR = location({
  id: 'loc-c',
  name: 'Chur',
  code: 'CH',
  locationTypes: ['workshop'],
  addressStreet: 'Seestrasse',
  addressCanton: 'GR',
  addressCountry: 'LI',
  phone: '+41811111111',
  contactPerson: 'Carla',
  email: 'c@example.ch',
  leadEmail: 'c-lead@example.ch',
  geoLat: 48,
  geoLng: 9,
  holidayCalendarId: 'cal-c',
  letterheadAddressOverride: 'C-Strasse 1\n7000 Chur',
  isActive: false,
  validFrom: '2026-11-01',
  validTo: '2028-01-01',
  updatedAt: '2026-12-01T10:00:00Z',
})
const AARAU = location({
  id: 'loc-a',
  name: 'Aarau',
  code: 'AA',
  locationTypes: ['body_shop'],
  addressStreet: 'Ahornweg',
  addressCanton: 'AG',
  addressCountry: 'AT',
  phone: '+41311111111',
  contactPerson: 'Anna',
  email: 'a@example.ch',
  leadEmail: 'a-lead@example.ch',
  geoLat: 46,
  geoLng: 7,
  holidayCalendarId: 'cal-a',
  letterheadAddressOverride: 'A-Strasse 1\n5000 Aarau',
  isActive: true,
  validFrom: '2026-01-05',
  validTo: '2027-02-01',
  updatedAt: '2026-02-01T10:00:00Z',
})
const BERN = location({
  id: 'loc-b',
  name: 'Bern',
  code: 'BE',
  locationTypes: ['showroom'],
  addressStreet: 'Bahnhofstrasse',
  addressCanton: 'BE',
  addressCountry: 'CH',
  phone: '+41441111111',
  contactPerson: 'Beat',
  email: 'b@example.ch',
  leadEmail: 'b-lead@example.ch',
  geoLat: 47,
  geoLng: 8,
  holidayCalendarId: 'cal-b',
  letterheadAddressOverride: 'B-Strasse 1\n3000 Bern',
  isActive: true,
  validFrom: '2026-03-01',
  validTo: '2027-10-01',
  updatedAt: '2026-10-01T10:00:00Z',
})

const COLUMNS = [
  'Name', 'Kürzel', 'Art', 'Adresse', 'Kanton', 'Land', 'Telefon', 'Ansprechperson', 'E-Mail', 'E-Mail für Anfragen',
  'Koordinaten', 'Feiertagskalender', 'Adressblock im Briefkopf', 'Gültig ab', 'Gültig bis', 'Status', 'Geändert am',
]

function install(items = [CHUR, AARAU, BERN]) {
  // A stored layout that hides nothing: every column shows.
  window.localStorage.setItem(
    GRID_STORAGE_KEY,
    JSON.stringify({ schemaVersion: 1, sort: [], columnLayout: { order: [], hidden: [], widths: {}, pinnedLeft: [] } }),
  )
  installFakeBackend([
    { method: 'GET', match: /\/dealerships\/dealership-1\/locations$/, handler: () => ({ items }) },
    { method: 'GET', match: /\/holiday-calendars$/, handler: () => CALENDARS },
  ])
}

/** The sites in the order the grid shows them, by name. */
function namesShown(table: HTMLElement) {
  return within(table)
    .getAllByRole('row')
    .map((row) => ['Aarau', 'Bern', 'Chur'].find((name) => within(row).queryByText(name)))
    .filter(Boolean)
}

const header = (table: HTMLElement, name: string) =>
  within(table).getAllByRole('columnheader').find((h) => h.textContent?.trim() === name) as HTMLElement

afterEach(() => window.localStorage.clear())

describe('LocationsListPage — every column sorts in the browser (KAN-947)', () => {
  it('every header sorts: ascending, descending, then the API order again', async () => {
    const user = userEvent.setup()
    install()
    renderWithProviders(<LocationsListPage />, { route: '/administration/business/locations' })
    const table = await screen.findByRole('table')
    await within(table).findByText('Aarau')
    await within(table).findByText('Kalender C') // the calendar labels have landed

    const headers = within(table).getAllByRole('columnheader').filter((h) => h.textContent?.trim() !== '')
    expect(headers.map((h) => h.textContent?.trim())).toEqual(COLUMNS)
    expect(headers.filter((h) => !h.hasAttribute('aria-sort')).map((h) => h.textContent)).toEqual([])
    expect(namesShown(table)).toEqual(['Chur', 'Aarau', 'Bern'])

    for (const name of COLUMNS) {
      await user.click(header(table, name))
      expect(header(table, name), name).toHaveAttribute('aria-sort', 'ascending')
      expect(namesShown(table), `${name} ascending`).toEqual(['Aarau', 'Bern', 'Chur'])
      await user.click(header(table, name))
      expect(header(table, name), name).toHaveAttribute('aria-sort', 'descending')
      // Status has two values: the two active sites keep the API's order.
      expect(namesShown(table), `${name} descending`).toEqual(name === 'Status' ? ['Chur', 'Aarau', 'Bern'] : ['Chur', 'Bern', 'Aarau'])
      await user.click(header(table, name))
      expect(header(table, name), name).toHaveAttribute('aria-sort', 'none')
      expect(namesShown(table), `${name} default`).toEqual(['Chur', 'Aarau', 'Bern'])
    }
  })

  it('puts an empty value last in either direction and reads the sort from the URL', async () => {
    const user = userEvent.setup()
    // Aarau has no Kürzel: it would sort first ascending and last descending if empty were
    // not kept last, so both directions prove it.
    install([CHUR, location({ ...AARAU, code: null }), BERN])
    renderWithProviders(<LocationsListPage />, { route: '/administration/business/locations?sort=code:desc' })
    const table = await screen.findByRole('table')
    await within(table).findByText('Aarau')

    expect(header(table, 'Kürzel')).toHaveAttribute('aria-sort', 'descending')
    expect(namesShown(table)).toEqual(['Chur', 'Bern', 'Aarau'])
    await user.click(header(table, 'Kürzel'))
    await user.click(header(table, 'Kürzel'))
    expect(header(table, 'Kürzel')).toHaveAttribute('aria-sort', 'ascending')
    expect(namesShown(table)).toEqual(['Bern', 'Chur', 'Aarau'])
  })
})

describe('LocationsListPage — the row menu (FR-UI-05, KAN-947)', () => {
  it('holds «Öffnen», «In neuem Tab öffnen» and «Link kopieren»; the new tab opens the site', async () => {
    const user = userEvent.setup()
    install([CHUR])
    renderWithProviders(<LocationsListPage />)
    await screen.findByText('Chur')
    await expectRowMenuLinks(
      user,
      screen.getByRole('button', { name: i18n.t('common.rowActionsLabel') }),
      [i18n.t('locations.actions.open')],
      `/administration/business/locations/${CHUR.id}`,
    )
  })
})
