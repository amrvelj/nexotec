// @vitest-environment jsdom
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { SalesListPage } from './SalesListPage'

// KAN-1375 (HO-01, H-11): the view «Übergaben» — the chip asks the server for the signed
// contracts (`handovers=true`) by the agreed day and time, undated last, lives in the URL, and
// shows the handover's columns; a date-only day reads the same in any browser time zone.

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

const deal = (overrides: Record<string, unknown>) => ({
  id: 'd-1',
  tenantId: 'dealership-1',
  entityType: 'offer',
  number: 'O-2026-0001',
  status: 'open',
  offerId: 'o-1',
  offerNumber: 'O-2026-0001',
  contractId: null,
  contractNumber: null,
  contactId: 'k-1',
  contactLabel: 'Ursula Vogt',
  contactLocality: 'Bern',
  vehicleLabel: 'VW Golf',
  ownerUserId: 'u-1',
  ownerLabel: 'Sara Seller',
  grossPrice: '25000.00',
  margin: null,
  documentsCount: 0,
  vehicleChangedAt: null,
  version: 1,
  createdAt: '2026-10-01T10:00:00Z',
  updatedAt: '2026-10-02T10:00:00Z',
  ...overrides,
})

const page = (items: unknown[]) => ({ items, nextCursor: null, total: items.length, totalIsEstimate: false })

/** The grid's headings, left to right, without the sort's rank. */
const headings = async () =>
  (await screen.findAllByRole('columnheader')).map((h) => (h.textContent ?? '').replace(/\d+$/, '')).filter(Boolean)

describe('SalesListPage — the view «Übergaben» (KAN-1375)', () => {
  // Check 7 of the delivery review: the agreed day reads the same in a browser west of UTC.
  let tz: string | undefined
  beforeAll(() => {
    tz = process.env.TZ
    process.env.TZ = 'Pacific/Honolulu'
  })
  afterAll(() => {
    if (tz === undefined) delete process.env.TZ
    else process.env.TZ = tz
  })

  it('the tab sends handovers=true sorted by the day and time, and lives in the URL', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([{ match: /^\/sales\/deals$/, handler: () => page([]) }])
    renderWithProviders(<SalesListPage />, { route: '/sales' })
    await waitFor(() => expect(backend.callsTo(/^\/sales\/deals$/).length).toBeGreaterThan(0))

    await user.click(screen.getByRole('button', { name: /^Übergaben(,|$)/ }))
    await waitFor(() => {
      const calls = backend.callsTo(/^\/sales\/deals$/).filter((c) => c.params.get('limit') === '50')
      const last = calls[calls.length - 1]
      expect(last.params.get('handovers')).toBe('true')
      expect(last.params.get('sort')).toBe('deliveryDate:asc,deliveryTime:asc')
    })
  })

  it('shows the agreed day, time and «voraussichtlich» in its columns', async () => {
    const signed = deal({
      entityType: 'contract', status: 'confirmed', number: 'C-000001', contractId: 'c-1', contractNumber: 'C-000001',
      deliveryDate: '2027-01-15', deliveryTime: '09:30', deliveryTentative: true,
    })
    installFakeBackend([{ match: /^\/sales\/deals$/, handler: () => page([signed]) }])
    renderWithProviders(<SalesListPage />, { route: '/sales?view=handovers' })
    const grid = within(await screen.findByRole('table'))
    const row = (await grid.findByText('C-000001')).closest('[role="row"]') as HTMLElement
    expect(within(row).getByText('15.01.2027')).toBeInTheDocument()
    expect(within(row).getByText('09:30')).toBeInTheDocument()
    expect(within(row).getByText('voraussichtlich')).toBeInTheDocument()
    // The user's other columns stay: the view adds its columns, it never stores a layout read
    // before the served schema arrived (every column hidden then).
    expect(within(row).getByText('Ursula Vogt')).toBeInTheDocument()
  })

  it('leaving the view leaves the list as it was: its columns stay the view\'s own', async () => {
    const user = userEvent.setup()
    installFakeBackend([{ match: /^\/sales\/deals$/, handler: () => page([deal({})]) }])
    renderWithProviders(<SalesListPage />, { route: '/sales?view=handovers' })
    expect(await screen.findByRole('columnheader', { name: /Übergabe am/ })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /^Alle(,|$)/ }))
    await waitFor(() => expect(screen.queryByRole('columnheader', { name: /Übergabe am/ })).toBeNull())
    expect(screen.getByRole('columnheader', { name: /Kontakt/ })).toBeInTheDocument()
  })

  // KAN-1376 (H-4): a deposit past its due day is marked in the view, on that row only.
  it('marks a deposit past its due day', async () => {
    const signed = (id: string, number: string, depositOverdue: boolean) =>
      deal({ id, entityType: 'contract', status: 'confirmed', number, contractId: id, contractNumber: number, depositOverdue })
    installFakeBackend([{ match: /^\/sales\/deals$/, handler: () => page([signed('c-1', 'C-000001', true), signed('c-2', 'C-000002', false)]) }])
    renderWithProviders(<SalesListPage />, { route: '/sales?view=handovers' })
    const grid = within(await screen.findByRole('table'))
    const row = async (number: string) => within((await grid.findByText(number)).closest('[role="row"]') as HTMLElement)
    expect((await row('C-000001')).getByText('Anzahlung überfällig')).toBeInTheDocument()
    expect((await row('C-000002')).queryByText('Anzahlung überfällig')).toBeNull()
    // The amount and the day are columns the seller can add; the view adds the mark alone.
    expect(screen.queryByRole('columnheader', { name: /zahlbar bis/ })).toBeNull()
  })

  // KAN-1378 (HO-04, H-9): a signed contract whose registration has an open point is marked too.
  it('marks a contract whose papers are open', async () => {
    const signed = (id: string, number: string, papersOpen: boolean) =>
      deal({ id, entityType: 'contract', status: 'confirmed', number, contractId: id, contractNumber: number, papersOpen })
    installFakeBackend([{ match: /^\/sales\/deals$/, handler: () => page([signed('c-1', 'C-000001', true), signed('c-2', 'C-000002', false)]) }])
    renderWithProviders(<SalesListPage />, { route: '/sales?view=handovers' })
    const grid = within(await screen.findByRole('table'))
    expect(screen.getByRole('columnheader', { name: /Papiere offen/ })).toBeInTheDocument()
    const row = async (number: string) => within((await grid.findByText(number)).closest('[role="row"]') as HTMLElement)
    expect((await row('C-000001')).getByText('Papiere offen')).toBeInTheDocument()
    expect((await row('C-000002')).queryByText('Papiere offen')).toBeNull()
  })

  it('opens with the day, the time, the marks and the customer, in that order', async () => {
    installFakeBackend([{ match: /^\/sales\/deals$/, handler: () => page([deal({})]) }])
    renderWithProviders(<SalesListPage />, { route: '/sales?view=handovers' })
    await waitFor(async () =>
      expect(await headings()).toEqual([
        'Nummer', 'Übergabe am', 'Übergabezeit', 'Anzahlung überfällig', 'Papiere offen', 'Kontakt', 'Fahrzeug', 'Übergabe voraussichtlich',
        'Art', 'Verkaufspreis', 'Verantwortlich', 'Status', 'Fahrzeug geändert', 'Marge', 'Geändert',
      ]),
    )
  })

  it('a layout the user saved keeps its order, its hidden columns and its widths', async () => {
    // As «Ansicht» stored it when the view still opened with the car before the handover's columns.
    const columnLayout = {
      order: ['number', 'entityType', 'contactLabel', 'vehicleLabel', 'deliveryDate', 'deliveryTime', 'deliveryTentative', 'depositOverdue', 'papersOpen', 'grossPrice'],
      hidden: ['vehicleLabel', 'depositOverdue', 'stockItemLabel', 'ownerLabel', 'status', 'vehicleChanged', 'margin', 'updatedAt', 'offerNumber', 'contractNumber', 'contractSignedAt', 'documentsCount', 'vehicleRemovedFromStockAt', 'depositAmount', 'depositDueDate', 'createdAt'],
      widths: { contactLabel: 310 },
      pinnedLeft: [],
    }
    installFakeBackend([
      { match: /^\/sales\/deals$/, handler: () => page([deal({})]) },
      { match: /\/me\/preferences\/grid:sales\.deals\.handovers$/, handler: () => ({ payload: { schemaVersion: 1, sort: [], columnLayout } }) },
    ])
    renderWithProviders(<SalesListPage />, { route: '/sales?view=handovers' })
    await waitFor(async () =>
      expect(await headings()).toEqual(['Nummer', 'Art', 'Kontakt', 'Übergabe am', 'Übergabezeit', 'Übergabe voraussichtlich', 'Papiere offen', 'Verkaufspreis']),
    )
    expect(screen.getByRole('columnheader', { name: /Kontakt/ }).style.flex).toBe('1 1 310px')
  })
})
