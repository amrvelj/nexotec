// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, type FakeRequest } from '../../../test/fakeBackend'
import type { StockItemRead } from '../../../api/types'
import { StockDetailPage } from './StockDetailPage'

// KAN-953 — the stock car's «Offerten & Verträge» renders the same row menu
// as the Sales list and Contact 360 (dealRowMenu.tsx, ADR-061), and reads
// every page of contracts with the cursor.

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

const ID = 'st-1'
const ITEM = {
  id: ID, stockNumber: 'S-000042', vehicleLabel: 'VW Golf GTI', vin: 'WVWZZZ1KZAW927001', vehicleId: null,
  condition: 'used', lifecycleStatus: 'in_stock', reservationState: 'none', leftStockAt: null, conditionChangeTargets: [],
  inStockAt: '2026-03-02T10:00:00Z', version: 1, createdAt: '2026-03-01T00:00:00Z', updatedAt: '2026-03-01T00:00:00Z',
} as unknown as StockItemRead

const contract = (id: string, over: Record<string, unknown> = {}) => ({
  id, contractNumber: `V-${id}`, offerId: null, status: 'pending', contactLabel: 'Anna Keller', vehicleLabel: 'VW Golf GTI',
  grossPrice: '27500.00', margin: null, updatedAt: '2026-11-03T10:00:00Z', ownerUserId: null, ownerLabel: null, ...over,
})

function install(contractPages: unknown[][], offers: unknown[] = []) {
  const contractsPage = (req: FakeRequest) => {
    const index = Number(req.params.get('cursor') ?? '0')
    return { items: contractPages[index], nextCursor: index + 1 < contractPages.length ? String(index + 1) : null, total: null, totalIsEstimate: true }
  }
  return installFakeBackend([
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}$`), handler: () => ITEM },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/ledger-entries$`), handler: () => ({ items: [] }) },
    { method: 'GET', match: /^\/sales\/offers$/, handler: () => ({ items: offers, nextCursor: null, total: offers.length, totalIsEstimate: false }) },
    { method: 'GET', match: /^\/sales\/contracts$/, handler: contractsPage },
  ])
}

function renderPage() {
  renderWithProviders(
    <Routes>
      <Route path="/stock/:id" element={<StockDetailPage />} />
    </Routes>,
    { route: `/stock/${ID}?tab=offersContracts` },
  )
}

describe('StockDetailPage — the deals grid row menu and paging (KAN-953)', () => {
  it('a contract row carries «Öffnen» and «Übernehmen», as on the Sales list (no «Vertrag erstellen»: it is the deal)', async () => {
    const user = userEvent.setup()
    install([[contract('k1')]])
    renderPage()

    const tab = await screen.findByRole('tab', { name: new RegExp(i18n.t('stockDetail.tabs.offersContracts')) })
    await user.click(tab)
    const [trigger] = await screen.findAllByRole('button', { name: i18n.t('common.rowActionsLabel') })
    await user.click(trigger)

    const items = (await screen.findAllByRole('menuitem')).map((item) => item.textContent)
    expect(items).toEqual([
      i18n.t('salesList.rowActions.open'),
      // FR-UI-05 (KAN-947): the navigate group ends in the row's two link items.
      i18n.t('common.rowMenuLink.openInNewTab'),
      i18n.t('common.rowMenuLink.copyLink'),
      i18n.t('dealOwner.takeOver'),
    ])
  })

  it('reads every page of contracts with the cursor', async () => {
    const user = userEvent.setup()
    const backend = install([Array.from({ length: 100 }, (_, i) => contract(`a${i}`)), [contract('b0')]])
    renderPage()

    await user.click(await screen.findByRole('tab', { name: new RegExp(i18n.t('stockDetail.tabs.offersContracts')) }))
    await waitFor(() => expect(screen.getByRole('table').getAttribute('aria-rowcount')).toBe('101'))
    expect(backend.callsTo(/^\/sales\/contracts$/, 'GET').map((c) => c.params.get('cursor'))).toEqual([null, '1'])
  })
})

describe('StockDetailPage — «Wieder öffnen» and «Löschen» on a cancelled offer row (KAN-928)', () => {
  it('a cancelled offer row on the stock car offers both, as on the Sales list', async () => {
    const user = userEvent.setup()
    install([[]], [
      {
        id: 'o1', offerNumber: 'O-000021', status: 'cancelled', contactLabel: 'Anna Keller', vehicleLabel: 'VW Golf GTI',
        grossPrice: '27500.00', margin: null, updatedAt: '2026-11-03T10:00:00Z', ownerUserId: null, ownerLabel: null,
      },
    ])
    renderPage()

    const tab = await screen.findByRole('tab', { name: new RegExp(i18n.t('stockDetail.tabs.offersContracts')) })
    await user.click(tab)
    const [trigger] = await screen.findAllByRole('button', { name: i18n.t('common.rowActionsLabel') })
    await user.click(trigger)

    const items = (await screen.findAllByRole('menuitem')).map((item) => item.textContent)
    expect(items).toContain(i18n.t('offerDetail.actions.reopen'))
    expect(items).toContain(i18n.t('offerDetail.actions.delete'))
  })
})
