// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Link, Route, Routes, useLocation } from 'react-router-dom'
import i18n from '../i18n'
import { renderWithProviders } from '../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend, readableModulesOf, status, type FakeRoute } from '../test/fakeBackend'
import { DmsShell } from './DmsShell'
import { recordAt } from './recentRecords'

// KAN-946 (FR-UI-08): the global search shows the records opened last while nothing is typed. Stored per user
// and kind (`recent:<entity>`, ten), as ids: what a row says is read from the record when the search opens.

const uuid = (n: number) => `0199b0a0-0000-7000-8000-${String(n).padStart(12, '0')}`
const [CONTACT, CAR, ORDER, SISTERS, GONE] = [1, 2, 3, 4, 5].map(uuid)

const entry = (id: string, minute: number, dealershipId = 'd-1') => ({
  id,
  dealershipId,
  openedAt: `2026-12-26T10:${String(minute).padStart(2, '0')}:00.000Z`,
})

function Where() {
  return <div>at {useLocation().pathname}</div>
}

function renderShell(route: string, stored: Record<string, unknown[]>, options: { entitlements?: string[]; routes?: FakeRoute[] } = {}) {
  const entitlements = options.entitlements ?? ALL_ENTITLEMENTS
  const backend = installFakeBackend([
    ...(options.routes ?? []),
    {
      method: 'GET',
      match: /\/me\/preferences$/,
      handler: () => ({
        items: Object.entries(stored).map(([scope, items]) => ({ scope, payload: { schemaVersion: 1, items }, updatedAt: null })),
      }),
    },
    {
      method: 'GET',
      match: /\/me\/preferences\/recent:/,
      handler: ({ pathname }) => ({ payload: { schemaVersion: 1, items: stored[decodeURIComponent(pathname.split('/').at(-1)!)] ?? [] } }),
    },
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: {
          id: 'user-1', dealershipId: 'd-1', firstName: 'Test', lastName: 'Advisor', email: 'advisor@example.ch',
          phone: null, role: 'sales', accessRoles: ['sales'], isDealerManager: false, employmentStatus: 'active',
          authIdentityId: 'auth-1', status: 'active', version: 1,
          createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
        },
        activeDealership: { id: 'd-1', legalName: 'Garage Nord AG' },
        memberships: [{ id: 'd-1', legalName: 'Garage Nord AG' }],
        entitlements,
        readableModules: readableModulesOf(entitlements),
      }),
    },
    {
      method: 'GET',
      match: new RegExp(`^/contacts/${CONTACT}$`),
      handler: () => ({
        id: CONTACT, contactNumber: 'K-000123', contactType: 'person', firstName: 'Hans', lastName: 'Kia', lifecycleStatus: 'active',
        address: { addressPostalCode: '3011', addressLocality: 'Bern' },
      }),
    },
    { method: 'GET', match: new RegExp(`^/contacts/${GONE}$`), handler: () => status(404, { code: 'not_found', message: 'x' }) },
    {
      method: 'GET',
      match: new RegExp(`^/inventory/stock-items/${CAR}$`),
      handler: () => ({ id: CAR, stockNumber: 'S-000004', vehicleLabel: 'Kia Ceed', plate: 'BE 123456', vin: 'KNAFX411BH5123456' }),
    },
    {
      method: 'GET',
      match: new RegExp(`^/service-orders/${ORDER}$`),
      handler: () => ({ id: ORDER, orderNumber: 'SA-2026-00002', contact: { contactId: CONTACT, label: 'Hans Kia' }, vehicleLabel: 'Kia Ceed' }),
    },
  ])
  renderWithProviders(
    <DmsShell>
      <Link to={`/contacts/${CONTACT}`}>den Kontakt öffnen</Link>
      <Link to="/contacts">zur Liste</Link>
      <Routes>
        <Route path="*" element={<Where />} />
      </Routes>
    </DmsShell>,
    { route },
  )
  return backend
}

// The shell mounts its content anew once the session is read: only then is a link there to stay.
const shellReady = () => screen.findByRole('button', { name: i18n.t('shell.globalSearch.placeholder') })

async function openContact() {
  await shellReady()
  await userEvent.click(screen.getByText('den Kontakt öffnen'))
}

async function openSearch() {
  await userEvent.click(await shellReady())
  return screen.findByRole('dialog')
}

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('the global search’s recently opened records (KAN-946, FR-UI-08)', () => {
  it('remembers a record opened on its detail screen, first of ten, as an id and nothing personal', async () => {
    const before = Array.from({ length: 10 }, (_, i) => entry(uuid(100 + i), 50 - i))
    const backend = renderShell('/contacts', { 'recent:contact': [...before.slice(0, 9), entry(CONTACT, 1)] })
    await openContact()

    await waitFor(() => expect(backend.callsTo(/\/me\/preferences\/recent:contact$/, 'PUT')).toHaveLength(1))
    const { items, ...rest } = backend.callsTo(/\/me\/preferences\/recent:contact$/, 'PUT')[0].body as { items: object[] }
    expect(rest).toEqual({ schemaVersion: 1 })
    expect(items).toHaveLength(10)
    expect(items[0]).toEqual({ id: CONTACT, dealershipId: 'd-1', openedAt: expect.any(String) })
    expect(items.slice(1)).toEqual(before.slice(0, 9))
  })

  it('remembers no list, no create page and no tab of a record twice', async () => {
    const backend = renderShell('/contacts', {})
    await openContact()
    await waitFor(() => expect(backend.callsTo(/\/me\/preferences\/recent:/, 'PUT')).toHaveLength(1))
    await userEvent.click(screen.getByText('zur Liste'))
    expect(await screen.findByText('at /contacts')).toBeInTheDocument()
    expect(backend.callsTo(/\/me\/preferences\/recent:/, 'PUT')).toHaveLength(1)
  })

  it('shows them newest first while nothing is typed, and Enter opens the chosen one', async () => {
    renderShell('/stock', {
      'grid:x': [],
      'recent:contact': [entry(CONTACT, 20)],
      'recent:stockItem': [entry(CAR, 30), entry(SISTERS, 40, 'd-2')],
      'recent:serviceOrder': [entry(ORDER, 10)],
    })
    const dialog = await openSearch()
    expect(await within(dialog).findByText(i18n.t('shell.globalSearch.recents'))).toBeInTheDocument()
    const rows = within(dialog).getAllByRole('option')
    expect(rows.map((row) => row.textContent)).toEqual([
      'S-000004Kia CeedLager · BE 123456 · KNAFX411BH5123456',
      'K-000123Hans KiaKontakte · 3011 Bern',
      'SA-2026-00002Hans KiaAufträge · Kia Ceed',
    ])
    expect(rows[0]).toHaveAttribute('aria-selected', 'true')

    await userEvent.keyboard('{ArrowDown}{Enter}')
    expect(await screen.findByText(`at /contacts/${CONTACT}`)).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('leaves out what is gone and what the session does not read', async () => {
    const backend = renderShell(
      '/contacts',
      { 'recent:contact': [entry(GONE, 30), entry(CONTACT, 20)], 'recent:serviceOrder': [entry(ORDER, 40)] },
      { entitlements: ['sales'] },
    )
    const dialog = await openSearch()
    expect(await within(dialog).findByText('Hans Kia')).toBeInTheDocument()
    expect(within(dialog).getAllByRole('option')).toHaveLength(1)
    expect(backend.callsTo(/\/service-orders\//)).toHaveLength(0)
  })

  it('a draft offer has no row, and takes the place of none (KAN-1695)', async () => {
    const drafts = Array.from({ length: 10 }, (_, i) => uuid(200 + i))
    const SENT = uuid(300)
    const offer = (id: string, offerStatus: string, offerNumber: string | null) => ({
      method: 'GET' as const,
      match: new RegExp(`^/sales/offers/${id}$`),
      handler: () => ({ id, status: offerStatus, offerNumber, contactLabel: 'Laura Muster', vehicleLabel: 'Kia Ceed' }),
    })
    renderShell(
      '/contacts',
      { 'recent:offer': [...drafts.slice(0, 9).map((id, i) => entry(id, 50 - i)), entry(SENT, 20)], 'recent:contact': [entry(CONTACT, 10)] },
      { routes: [...drafts.map((id) => offer(id, 'draft', null)), offer(SENT, 'open', 'O-000029')] },
    )
    const dialog = await openSearch()
    expect(await within(dialog).findByText('Hans Kia')).toBeInTheDocument()
    expect(within(dialog).getAllByRole('option').map((row) => row.textContent)).toEqual([
      'O-000029Laura MusterOfferte · Kia Ceed',
      'K-000123Hans KiaKontakte · 3011 Bern',
    ])
  })

  it('shows nothing, and no error, when they cannot be read', async () => {
    renderShell('/contacts', {}, { routes: [{ method: 'GET', match: /\/me\/preferences$/, handler: () => status(500, {}) }] })
    const dialog = await openSearch()
    await waitFor(() => expect(dialog.querySelector('[aria-busy="true"]')).toBeNull())
    expect(within(dialog).queryAllByRole('option')).toHaveLength(0)
    expect(within(dialog).queryByText(i18n.t('shell.globalSearch.error'))).toBeNull()
  })
})

describe('recordAt', () => {
  it.each([
    [`/contacts/${CONTACT}`, { entity: 'contact', id: CONTACT }],
    [`/aftersales/orders/${ORDER}/closing`, { entity: 'serviceOrder', id: ORDER }],
    [`/sales/offers/${CONTACT}`, { entity: 'offer', id: CONTACT }],
    [`/sales/contracts/${CONTACT}`, { entity: 'contract', id: CONTACT }],
    ['/contacts', null],
    ['/contacts/new', null],
    ['/sales/offers/new', null],
    [`/administration/business/locations/${CONTACT}`, null],
  ])('%s', (path, expected) => expect(recordAt(path)).toEqual(expected))
})
