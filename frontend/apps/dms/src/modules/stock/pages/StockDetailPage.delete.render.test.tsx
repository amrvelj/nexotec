// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useOverlay } from '@nexotec/ui-kit'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_GATED_CAPABILITIES, installFakeBackend, readerSession, status, type FakeHandler, type FakeRoute } from '../../../test/fakeBackend'
import type { StockItemPage, StockItemRead } from '../../../api/types'
import { StockDetailContent } from '../components/stock-detail/StockDetailContent'
import { StockDetailPage } from './StockDetailPage'
import { StockListPage } from './StockListPage'

// KAN-926 (PRD-Stock FR-I-04; Anto, 2026-12-11) — «Löschen» of a pipeline car never bought, last in
// the row menu of the list and the detail: asked once, sent with If-Match, and the car is gone. A
// car that may not be deleted shows the entry disabled with the server's reason; a role that may not
// write stock items does not see it. An address of a deleted car says so.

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

const ID = 'st-926'
const NOW = '2026-12-01T09:00:00Z'
const CAR = {
  id: ID, stockNumber: 'S-000926', vehicleLabel: 'Skoda Enyaq 85', vin: null, vehicleId: null, condition: 'new',
  conditionChangeTargets: ['demo', 'tagesz'], lifecycleStatus: 'pipeline', reservationState: 'none', ageingBucket: null,
  basePrice: null, listPrice: '52000.00', effectivePrice: '49900.00', purchasePrice: null, purchaseDate: null,
  inStockAt: null, leftStockAt: null, configurationId: null, configurationLabel: null, isInvoiceable: false,
  version: 3, createdAt: NOW, updatedAt: NOW, deleteBlockedBy: [],
} as unknown as StockItemRead

const page = (items: StockItemRead[]): StockItemPage => ({ items, nextCursor: null, total: items.length, totalIsEstimate: false })
const ITEM_PATH = new RegExp(`^/inventory/stock-items/${ID}$`)
const refusal = (code: number, details: Record<string, unknown>) => status(code, { error: { code: 'conflict', message: 'English, for logs', details } })

/** A stock of one car, which the DELETE takes out unless `onDelete` answers otherwise. */
function install({ car = CAR, onDelete, extra = [] }: { car?: StockItemRead; onDelete?: FakeHandler; extra?: FakeRoute[] } = {}) {
  let gone = false
  const backend = installFakeBackend([
    ...extra,
    { method: 'GET', match: /^\/inventory\/stock-items$/, handler: () => page(gone ? [] : [car]) },
    { method: 'GET', match: ITEM_PATH, handler: () => (gone ? status(404, { error: { code: 'not_found', message: 'x' } }) : car) },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/ledger-entries$`), handler: () => ({ items: [] }) },
    {
      method: 'DELETE',
      match: ITEM_PATH,
      handler: (req) => {
        if (onDelete) return onDelete(req)
        gone = true
        return status(204)
      },
    },
  ])
  return backend
}

function render(route: string) {
  renderWithProviders(
    <Routes>
      <Route path="/stock" element={<StockListPage />} />
      <Route path="/stock/:id" element={<StockDetailPage />} />
    </Routes>,
    { route },
  )
}

const action = () => i18n.t('stockDetail.delete.action')

async function askFromDetail(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole('button', { name: i18n.t('common.moreActions') }))
  await user.click(await screen.findByRole('menuitem', { name: action() }))
  return screen.findByRole('dialog', { name: i18n.t('stockDetail.delete.title', { stockNumber: 'S-000926' }) })
}

afterEach(async () => {
  cleanup()
  await i18n.changeLanguage('de')
})

describe('«Löschen» of a pipeline car (KAN-926)', () => {
  it('from the list: opens the car with the question, deletes with If-Match and comes back to a list without it', async () => {
    const user = userEvent.setup()
    const backend = install()
    render('/stock')
    await screen.findByText('S-000926')
    await user.click(screen.getByRole('button', { name: i18n.t('common.rowActionsLabel') }))
    await user.click(await screen.findByRole('menuitem', { name: action() }))

    const dialog = await screen.findByRole('dialog', { name: 'Fahrzeug S-000926 löschen?' })
    expect(within(dialog).getByText('Skoda Enyaq 85 verschwindet aus dem Lager und kann nicht zurückgeholt werden.')).toBeInTheDocument()
    expect(within(dialog).getByText(/Offene Offerten und Verträge mit diesem Fahrzeug bleiben bestehen/)).toBeInTheDocument()
    expect(backend.callsTo(ITEM_PATH, 'DELETE')).toHaveLength(0)

    await user.click(within(dialog).getByRole('button', { name: action() }))

    expect(await screen.findByText(i18n.t('stockList.emptyState.title'))).toBeInTheDocument()
    expect(screen.queryByText('S-000926')).toBeNull()
    const calls = backend.callsTo(ITEM_PATH, 'DELETE')
    expect(calls).toHaveLength(1)
    expect(calls[0].headers.get('If-Match')).toBe('3')
  })

  it('«Abbrechen» sends nothing and stays on the car', async () => {
    const user = userEvent.setup()
    const backend = install()
    render(`/stock/${ID}`)
    const dialog = await askFromDetail(user)
    await user.click(within(dialog).getByRole('button', { name: i18n.t('common.cancel') }))

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(screen.getAllByText('Skoda Enyaq 85').length).toBeGreaterThan(0)
    expect(backend.callsTo(ITEM_PATH, 'DELETE')).toHaveLength(0)
  })

  it('a refusal is said in the UI language and the car stays', async () => {
    const user = userEvent.setup()
    install({ onDelete: () => refusal(409, { reason: 'stock_item_delete_listed', channels: ['website'] }) })
    render(`/stock/${ID}`)
    const dialog = await askFromDetail(user)
    await user.click(within(dialog).getByRole('button', { name: action() }))

    expect(await within(dialog).findByRole('alert')).toHaveTextContent('Das Fahrzeug ist noch inseriert.')
    expect(within(dialog).queryByRole('button', { name: i18n.t('common.inlineEdit.reload') })).toBeNull()
  })

  it('a car changed meanwhile offers «Neu laden», then goes with the version read anew', async () => {
    const user = userEvent.setup()
    let version = 3
    const backend = install({
      extra: [{ method: 'GET', match: ITEM_PATH, handler: () => ({ ...CAR, version }) }],
      onDelete: (req) => {
        if (req.headers.get('If-Match') === '4') return status(204)
        version = 4
        return refusal(409, { currentVersion: 4, ifMatchVersion: 3 })
      },
    })
    render(`/stock/${ID}`)
    const dialog = await askFromDetail(user)
    await user.click(within(dialog).getByRole('button', { name: action() }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(i18n.t('apiRefusal.staleVersion'))

    await user.click(within(dialog).getByRole('button', { name: i18n.t('common.inlineEdit.reload') }))
    await waitFor(() => expect(backend.callsTo(ITEM_PATH, 'GET').length).toBeGreaterThan(1))
    await waitFor(() => expect(within(dialog).queryByRole('alert')).toBeNull())
    await user.click(within(dialog).getByRole('button', { name: action() }))

    await waitFor(() => expect(backend.callsTo(ITEM_PATH, 'DELETE').at(-1)!.headers.get('If-Match')).toBe('4'))
    expect(await screen.findByRole('heading', { name: i18n.t('stockList.title') })).toBeInTheDocument()
  })

  it('a car already gone (404) counts as deleted', async () => {
    const user = userEvent.setup()
    install({ onDelete: () => status(404, { error: { code: 'not_found', message: 'x' } }) })
    render(`/stock/${ID}`)
    const dialog = await askFromDetail(user)
    await user.click(within(dialog).getByRole('button', { name: action() }))

    expect(await screen.findByRole('heading', { name: i18n.t('stockList.title') })).toBeInTheDocument()
  })

  it('a bought car shows it disabled with the reason, in the list and on the car', async () => {
    const user = userEvent.setup()
    const bought = { ...CAR, deleteBlockedBy: ['stock_item_delete_bought'] } as StockItemRead
    const reason = i18n.t('apiRefusal.reasons.stock_item_delete_bought')
    for (const [route, button] of [['/stock', 'common.rowActionsLabel'], [`/stock/${ID}`, 'common.moreActions']] as const) {
      install({ car: bought })
      render(route)
      await user.click(await screen.findByRole('button', { name: i18n.t(button) }))
      const entry = await screen.findByRole('menuitem', { name: (name) => name.startsWith(action()) })
      expect(entry).toHaveAttribute('data-disabled')
      expect(entry).toHaveTextContent(reason)
      cleanup()
    }
  })

  it('a role that may not write stock items does not see it', async () => {
    const user = userEvent.setup()
    install({ extra: [readerSession({}, { writableCapabilities: ALL_GATED_CAPABILITIES.filter((c) => c !== 'stock_items') })] })
    render(`/stock/${ID}`)
    await user.click(await screen.findByRole('button', { name: i18n.t('common.moreActions') }))
    await screen.findByRole('menu')
    expect(screen.queryByRole('menuitem', { name: action() })).toBeNull()
  })

  it('over a deal it closes its own overlay and leaves the deal where it is', async () => {
    const user = userEvent.setup()
    install()
    function Deal() {
      const overlay = useOverlay()
      return (
        <button type="button" onClick={() => overlay.push({ key: 'car', content: <StockDetailContent stockItemId={ID} embedded /> })}>
          open the car
        </button>
      )
    }
    renderWithProviders(
      <Routes>
        <Route path="/sales/offers/o1" element={<Deal />} />
        <Route path="/stock" element={<p>stock list</p>} />
      </Routes>,
      { route: '/sales/offers/o1' },
    )
    await user.click(screen.getByRole('button', { name: 'open the car' }))
    const dialog = await askFromDetail(user)
    await user.click(within(dialog).getByRole('button', { name: action() }))

    await waitFor(() => expect(screen.queryByText('Skoda Enyaq 85')).toBeNull())
    expect(screen.getByRole('button', { name: 'open the car' })).toBeInTheDocument()
    expect(screen.queryByText('stock list')).toBeNull()
  })
})

// KAN-1727 (Anto, 2026-12-27, option B): what is booked on the car is named before it goes.
describe('«Löschen» of a car with booked amounts (KAN-1727)', () => {
  const booked = (over: Partial<NonNullable<StockItemRead['bookedOnDelete']>> = {}) =>
    ({ ...CAR, bookedOnDelete: { costs: '1350.00', revenues: '0.00', entryCount: 2, ...over } }) as StockItemRead

  it('names the amounts first, and sends how many entries it named', async () => {
    const user = userEvent.setup()
    const backend = install({ car: booked() })
    render(`/stock/${ID}`)
    const dialog = await askFromDetail(user)
    expect(dialog).toHaveTextContent("Auf dieses Fahrzeug sind 2 Beträge gebucht: Kosten CHF 1'350.00, Erlöse CHF 0.00.")
    expect(dialog).toHaveTextContent('Im Wagenbuch und im Änderungsprotokoll bleiben sie gespeichert.')
    expect(backend.callsTo(ITEM_PATH, 'DELETE')).toHaveLength(0)

    await user.click(within(dialog).getByRole('button', { name: action() }))

    expect(await screen.findByRole('heading', { name: i18n.t('stockList.title') })).toBeInTheDocument()
    expect(backend.callsTo(ITEM_PATH, 'DELETE').map((call) => call.params.get('bookedEntries'))).toEqual(['2'])
  })

  it('a car with nothing booked says nothing of amounts', async () => {
    const user = userEvent.setup()
    const backend = install()
    render(`/stock/${ID}`)
    const dialog = await askFromDetail(user)
    expect(dialog).not.toHaveTextContent('gebucht')
    await user.click(within(dialog).getByRole('button', { name: action() }))
    await waitFor(() => expect(backend.callsTo(ITEM_PATH, 'DELETE')).toHaveLength(1))
    expect(backend.callsTo(ITEM_PATH, 'DELETE')[0].params.has('bookedEntries')).toBe(false)
  })

  it('an amount booked meanwhile is shown by «Neu laden» before the car can go', async () => {
    const user = userEvent.setup()
    let entries = 1
    const backend = install({
      extra: [{ method: 'GET', match: ITEM_PATH, handler: () => booked({ costs: entries === 1 ? '350.00' : '1350.00', entryCount: entries }) }],
      onDelete: (req) => {
        if (req.params.get('bookedEntries') === '2') return status(204)
        entries = 2
        return refusal(409, { reason: 'stock_item_delete_ledger', reasons: ['stock_item_delete_ledger'] })
      },
    })
    render(`/stock/${ID}`)
    const dialog = await askFromDetail(user)
    expect(dialog).toHaveTextContent('Auf dieses Fahrzeug ist 1 Betrag gebucht: Kosten CHF 350.00')
    await user.click(within(dialog).getByRole('button', { name: action() }))
    expect(await within(dialog).findByText(i18n.t('apiRefusal.reasons.stock_item_delete_ledger'))).toBeInTheDocument()

    await user.click(within(dialog).getByRole('button', { name: i18n.t('common.inlineEdit.reload') }))
    await waitFor(() => expect(dialog).toHaveTextContent("sind 2 Beträge gebucht: Kosten CHF 1'350.00"))
    await user.click(within(dialog).getByRole('button', { name: action() }))

    await waitFor(() => expect(backend.callsTo(ITEM_PATH, 'DELETE').at(-1)!.params.get('bookedEntries')).toBe('2'))
  })

  it('a role without prices cannot be told the amounts, so it cannot delete the car', async () => {
    const user = userEvent.setup()
    const backend = install({ car: booked({ costs: null, revenues: null }) })
    render(`/stock/${ID}`)
    const dialog = await askFromDetail(user)
    const reason = within(dialog).getByRole('alert')
    expect(reason).toHaveTextContent(i18n.t('stockDetail.delete.bookedHidden'))
    // KAN-847: the button is never held back; its click sends nothing and leads to the reason.
    await user.click(within(dialog).getByRole('button', { name: action() }))
    expect(reason).toHaveFocus()
    expect(backend.callsTo(ITEM_PATH, 'DELETE')).toHaveLength(0)
  })
})

// What stood in the way goes on the car's own page: the entry follows without a reload of the page.
describe('«Löschen» follows what the page itself changes (KAN-926)', () => {
  it('a listing withdrawn from the website makes the car deletable', async () => {
    const user = userEvent.setup()
    let listed = true
    const website = () => ({ isListed: listed, version: 1, blockingConditions: [] })
    const backend = install({
      extra: [
        { method: 'GET', match: ITEM_PATH, handler: () => ({ ...CAR, deleteBlockedBy: listed ? ['stock_item_delete_listed'] : [] }) },
        { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/media$`), handler: () => [] },
        { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/website-listing$`), handler: website },
        {
          method: 'POST',
          match: new RegExp(`^/inventory/stock-items/${ID}/website-listing/unpublish$`),
          handler: () => {
            listed = false
            return website()
          },
        },
      ],
    })
    render(`/stock/${ID}?tab=publishing`)
    const withdraw = await screen.findByRole('button', { name: i18n.t('stockDetail.publishing.website.unpublish') })
    const reads = backend.callsTo(ITEM_PATH, 'GET').length
    await user.click(withdraw)
    await screen.findByText(i18n.t('stockDetail.publishing.website.notListed'))
    await waitFor(() => expect(backend.callsTo(ITEM_PATH, 'GET').length).toBeGreaterThan(reads))

    await user.click(screen.getByRole('button', { name: i18n.t('common.moreActions') }))
    expect(await screen.findByRole('menuitem', { name: action() })).not.toHaveAttribute('data-disabled')
  })
})

describe('the address of a car that is not in stock (KAN-926)', () => {
  const missing: FakeRoute = { method: 'GET', match: ITEM_PATH, handler: () => status(404, { error: { code: 'not_found', message: 'x' } }) }

  it.each(['de', 'fr', 'it', 'en'] as const)('says so and leads to the list (%s)', async (language) => {
    await i18n.changeLanguage(language)
    install({ extra: [missing] })
    render(`/stock/${ID}`)

    expect(await screen.findByText(i18n.t('stockDetail.notFound.title'))).toBeInTheDocument()
    expect(screen.getByRole('link', { name: i18n.t('stockDetail.notFound.toList') })).toHaveAttribute('href', '/stock')
    expect(screen.queryByText(i18n.t('stockDetail.errors.failedToLoad'))).toBeNull()
  })

  it('any other failure stays a failure', async () => {
    install({ extra: [{ ...missing, handler: () => status(500, { error: { code: 'internal', message: 'x' } }) }] })
    render(`/stock/${ID}`)
    expect(await screen.findByText(i18n.t('stockDetail.errors.failedToLoad'))).toBeInTheDocument()
  })
})
