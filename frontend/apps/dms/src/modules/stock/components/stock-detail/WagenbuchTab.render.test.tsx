// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useLocation } from 'react-router-dom'
import { useAuth } from '../../../../auth/AuthContext'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, readerSession } from '../../../../test/fakeBackend'
import type { LedgerEntryRead } from '../../../../api/types'
import { WagenbuchTab } from './WagenbuchTab'

// The kit's DataGrid virtualises its rows; jsdom has no layout, so every row is drawn.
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

afterEach(() => {
  cleanup()
  window.localStorage.clear()
})

// KAN-872 (ADR-370): a role reading Lager «ohne Preise» gets the Wagenbuch's entries with their
// amounts null. The rows stay (what was booked, when), without the amount's column and the result.
// A session read before the setting changed still draws both: «—», never CHF 0 — a result of zero
// would be a figure the reader was never given.

const ENTRY: LedgerEntryRead = {
  id: 'l-1',
  stockItemId: 'st-1',
  category: 'aufbereitung',
  direction: 'cost',
  amount: '480.00',
  occurredAt: '2026-12-01T08:00:00Z',
  sourceRef: 'k-1',
  isAuto: false,
  createdAt: '2026-12-01T08:00:00Z',
}

/** Says when the session is there: before, no figure is drawn for anyone. */
function SessionProbe() {
  return useAuth().loading ? null : <div>session ready</div>
}

function LocationProbe() {
  const location = useLocation()
  return <div data-testid="location-search">{location.search}</div>
}

async function renderTab(
  entries: LedgerEntryRead[],
  route = '/stock/st-1?tab=wagenbuch',
  session = readerSession({}, { writableCapabilities: [] }),
) {
  installFakeBackend([
    session,
  ])
  renderWithProviders(
    <>
      <LocationProbe />
      <WagenbuchTab entries={entries} locale="de-CH" onRecordCost={async () => {}} canRecordCost={false} />
    </>,
    { route },
  )
  // Drawn before the session is there, the tab names no amount: wait for the session's column.
  await screen.findByRole('columnheader', { name: i18n.t('stockDetail.wagenbuch.columns.amount') })
}

describe('WagenbuchTab — the amounts withheld (KAN-872 PR-3)', () => {
  it('shows the amounts and the result when they are given', async () => {
    await renderTab([ENTRY])
    const table = screen.getByRole('table', { name: i18n.t('stockDetail.tabs.wagenbuch') })
    expect(within(table).getByText(/480\.00/)).toBeInTheDocument()
    expect(screen.getByText(i18n.t('stockDetail.wagenbuch.result')).parentElement?.textContent).toMatch(/480\.00/)
  })

  it('draws neither the amounts nor the result for a reader without prices, and keeps the rows', async () => {
    installFakeBackend([readerSession({ stock: false })])
    renderWithProviders(
      <>
        <SessionProbe />
        <WagenbuchTab entries={[{ ...ENTRY, amount: null }]} locale="de-CH" onRecordCost={async () => {}} />
      </>,
      { route: '/stock/st-1?wagenbuchSort=amount:desc' },
    )
    expect(await screen.findByText('01.12.2026')).toBeInTheDocument()
    await screen.findByText('session ready')
    const headings = screen.getAllByRole('columnheader').map((h) => h.textContent)
    expect(headings).not.toContain(i18n.t('stockDetail.wagenbuch.columns.amount'))
    expect(headings).toContain(i18n.t('stockDetail.wagenbuch.columns.category'))
    expect(screen.queryByText(i18n.t('stockDetail.wagenbuch.result'))).not.toBeInTheDocument()
  })

  it('reads «—» for every withheld amount and for the result, never CHF 0', async () => {
    await renderTab([{ ...ENTRY, amount: null }, { ...ENTRY, id: 'l-2', category: 'reparatur', amount: null }])
    const rows = bodyRows()
    expect(rows).toHaveLength(2)
    for (const row of rows) expect(row.textContent).toContain('—')
    const result = screen.getByText(i18n.t('stockDetail.wagenbuch.result')).parentElement
    expect(result?.textContent).toContain('—')
    expect(result?.textContent).not.toMatch(/CHF/)
    expect(screen.getByRole('table').textContent).not.toMatch(/CHF/)
  })
})

/** The grid's rows, header row left out, in the order drawn. */
function bodyRows() {
  return within(screen.getByRole('table')).getAllByRole('row').filter((row) => within(row).queryAllByRole('columnheader').length === 0)
}

function header(key: string) {
  return within(screen.getByRole('table'))
    .getAllByRole('columnheader')
    .find((h) => h.textContent === i18n.t(key))!
}

// KAN-947: the Wagenbuch is read whole, so every column sorts in the browser (ADR-158); the sort
// is in the URL under its own key (ADR-056), and a column sorts by what its cell shows.
const PURCHASE: LedgerEntryRead = { ...ENTRY, id: 'l-buy', category: 'einstandspreis', amount: '24500.00', occurredAt: '2026-11-10T08:00:00Z', isAuto: true }
const SALE: LedgerEntryRead = { ...ENTRY, id: 'l-sale', category: 'verkaufserloes', direction: 'revenue', amount: '27900.00', occurredAt: '2026-12-10T08:00:00Z', isAuto: true }
const REPAIR: LedgerEntryRead = { ...ENTRY, id: 'l-rep', category: 'reparatur', amount: '1200.00', occurredAt: '2026-11-20T08:00:00Z' }
const LEDGER = [ENTRY, PURCHASE, SALE, REPAIR]
const firstCells = () => bodyRows().map((row) => within(row).getAllByRole('cell')[0]?.textContent ?? '')
const amounts = () => bodyRows().map((row) => row.textContent ?? '')

describe('WagenbuchTab — every column sorts in the browser (KAN-947)', () => {
  it('every header sorts', async () => {
    await renderTab(LEDGER)
    for (const column of ['occurredAt', 'category', 'amount', 'source']) {
      expect(header(`stockDetail.wagenbuch.columns.${column}`).hasAttribute('aria-sort')).toBe(true)
    }
  })

  it('a click on the date sorts ascending, then descending, and writes wagenbuchSort to the URL', async () => {
    await renderTab(LEDGER)
    await userEvent.click(header('stockDetail.wagenbuch.columns.occurredAt'))
    expect(firstCells()).toEqual(['10.11.2026', '20.11.2026', '01.12.2026', '10.12.2026'])
    expect(screen.getByTestId('location-search').textContent).toContain('wagenbuchSort=occurredAt%3Aasc')
    // The page's own tab parameter is kept.
    expect(screen.getByTestId('location-search').textContent).toContain('tab=wagenbuch')

    await userEvent.click(header('stockDetail.wagenbuch.columns.occurredAt'))
    expect(firstCells()).toEqual(['10.12.2026', '01.12.2026', '20.11.2026', '10.11.2026'])
    expect(screen.getByTestId('location-search').textContent).toContain('wagenbuchSort=occurredAt%3Adesc')
  })

  it('a link with the key opens sorted: the amount by its effect on the result', async () => {
    await renderTab(LEDGER, '/stock/st-1?tab=wagenbuch&wagenbuchSort=amount:asc')
    const order = amounts()
    // −24'500, −1'200, −480, +27'900
    expect(order[0]).toMatch(/24.500\.00/)
    expect(order[1]).toMatch(/1.200\.00/)
    expect(order[2]).toMatch(/480\.00/)
    expect(order[3]).toMatch(/27.900\.00/)
    expect(header('stockDetail.wagenbuch.columns.amount').getAttribute('aria-sort')).toBe('ascending')
  })

  it('the category sorts by the label the cell shows', async () => {
    await renderTab(LEDGER, '/stock/st-1?wagenbuchSort=category:asc')
    const labels = bodyRows().map((row) => within(row).getAllByRole('cell')[1]?.textContent ?? '')
    expect(labels).toEqual([...labels].sort((a, b) => a.localeCompare(b, 'de-CH')))
    expect(new Set(labels).size).toBe(4)
  })

  // KAN-1249: the German labels above sort in the same order as their codes, so that test alone
  // would pass a sort by code. In English they do not: by code the order would be Reconditioning
  // (aufbereitung), Acquisition cost (einstandspreis), Repair, Sale proceeds.
  it('the category sorts by the label, not by the code (English labels)', async () => {
    const before = i18n.language
    await i18n.changeLanguage('en')
    try {
      await renderTab(LEDGER, '/stock/st-1?wagenbuchSort=category:asc')
      const labels = bodyRows().map((row) => within(row).getAllByRole('cell')[1]?.textContent ?? '')
      expect(labels).toEqual(['Acquisition cost', 'Reconditioning', 'Repair', 'Sale proceeds'])
      cleanup()
      await renderTab(LEDGER, '/stock/st-1?wagenbuchSort=category:desc')
      const descending = bodyRows().map((row) => within(row).getAllByRole('cell')[1]?.textContent ?? '')
      expect(descending).toEqual(['Sale proceeds', 'Repair', 'Reconditioning', 'Acquisition cost'])
    } finally {
      await i18n.changeLanguage(before)
    }
  })

  it('the source sorts by its label, automatic and manual entries together', async () => {
    await renderTab(LEDGER, '/stock/st-1?wagenbuchSort=source:desc')
    const sources = bodyRows().map((row) => within(row).getAllByRole('cell')[3]?.textContent ?? '')
    const auto = i18n.t('stockDetail.wagenbuch.auto')
    const manual = i18n.t('stockDetail.wagenbuch.manual')
    const expected = [auto, manual].sort((a, b) => b.localeCompare(a, 'de-CH'))
    expect(sources).toEqual([expected[0], expected[0], expected[1], expected[1]])
  })

  it('a withheld amount sorts last in either direction', async () => {
    await renderTab([{ ...ENTRY, amount: null }, PURCHASE], '/stock/st-1?wagenbuchSort=amount:desc')
    expect(amounts()[1]).toContain('—')
    cleanup()
    await renderTab([{ ...ENTRY, amount: null }, PURCHASE], '/stock/st-1?wagenbuchSort=amount:asc')
    expect(amounts()[1]).toContain('—')
  })
})
