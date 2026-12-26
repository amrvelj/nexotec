// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useAuth } from '../../../auth/AuthContext'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, readerSession } from '../../../test/fakeBackend'
import type { SalesContractRead, SalesOfferRead } from '../../../api/types'
import { DealVehicleContainer } from '../components/deal-workspace/DealWorkspaceContainers'
import { ContractDetailPage } from './ContractDetailPage'
import { OfferDetailContent } from './OfferDetailPage'
import { SalesListPage } from './SalesListPage'

// KAN-570 (Anto, 2026-11-05, option A) — the stock number an offer or a
// contract carries since KAN-157 is shown beside the car: in the vehicle
// container of the offer workspace and the pending contract, in the header
// of the sent offer and of a contract past editing. It opens the stock
// detail as an overlay (ADR-059). The Sales grid offers it as a column,
// hidden by default.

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

const STOCK = 'S-000042'
const stockNumberText = () => i18n.t('offerWorkspace.vehicle.stockNumber', { stockNumber: STOCK })

const OFFER = {
  id: 'o1',
  offerNumber: 'O-000001',
  status: 'open',
  version: 2,
  vehicleSource: 'stock',
  stockItemId: 's1',
  stockItemLabel: STOCK,
  vehicleLabel: 'Seat Leon',
} as unknown as SalesOfferRead

const CONTRACT = {
  id: 'k1',
  contractNumber: 'C-000001',
  offerNumber: 'O-000001',
  status: 'confirmed',
  version: 3,
  contactId: 'cust-1',
  contactLabel: 'Ursula Vogt',
  vehicleSource: 'stock',
  stockItemId: 's1',
  stockItemLabel: STOCK,
  vehicleLabel: 'Seat Leon',
  grossPrice: '32000.00',
  tradeInValue: null,
  payable: null,
  margin: null,
  financing: null,
} as unknown as SalesContractRead

afterEach(async () => {
  cleanup()
  await i18n.changeLanguage('de')
})

/** Says when the session is there: before, nothing of another module is offered to anyone. */
function SessionReady() {
  return useAuth().loading ? null : <div>session ready</div>
}

async function opensTheStockDetail(backend: ReturnType<typeof installFakeBackend>) {
  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: stockNumberText() }))
  await waitFor(() => expect(backend.callsTo(/^\/inventory\/stock-items\/s1$/, 'GET').length).toBeGreaterThan(0))
  // KAN-948: the stock detail stands in the overlay with the page's padding, not against the edge.
  const layer = screen.getAllByRole('dialog').at(-1)!
  expect(layer.querySelector('[data-overlay-content]')).not.toBeNull()
}

describe('the vehicle container shows the stock number beside the car (KAN-570)', () => {
  it('stays live on a read-only draft (an offer with a live contract, KAN-426/KAN-501) while the writes are locked', async () => {
    const onOpenStockItem = vi.fn()
    installFakeBackend([])
    renderWithProviders(
      <DealVehicleContainer ownerType="offer" deal={OFFER} patch={async () => {}} save={vi.fn()} onOpenStockItem={onOpenStockItem} readOnly />,
    )

    const link = await screen.findByRole('button', { name: stockNumberText() })
    expect(link).toBeEnabled()
    await userEvent.setup().click(link)
    expect(onOpenStockItem).toHaveBeenCalledTimes(1)
  })

  it('locks the search and the configurator on a read-only draft without a car', async () => {
    installFakeBackend([])
    const empty = { ...OFFER, vehicleSource: null, stockItemId: null, stockItemLabel: null, vehicleLabel: null } as unknown as SalesOfferRead
    renderWithProviders(<DealVehicleContainer ownerType="offer" deal={empty} patch={async () => {}} save={vi.fn()} readOnly />)

    expect(await screen.findByRole('button', { name: i18n.t('offerWorkspace.vehicle.search') })).toBeDisabled()
    expect(screen.getByRole('button', { name: i18n.t('offerWorkspace.vehicle.configure') })).toBeDisabled()
  })

  // KAN-872: Lager closed to the user's roles — the deal still names its car, and leads nowhere he is refused.
  it('without a right to read Lager the stock number is no link, and no car is searched there', async () => {
    const backend = installFakeBackend([readerSession({ stock: null })])
    const empty = { ...OFFER, vehicleSource: null, stockItemId: null, stockItemLabel: null, vehicleLabel: null } as unknown as SalesOfferRead
    renderWithProviders(
      <>
        <SessionReady />
        <DealVehicleContainer ownerType="offer" deal={OFFER} patch={async () => {}} save={vi.fn()} onOpenStockItem={vi.fn()} />
        <DealVehicleContainer ownerType="offer" deal={empty} patch={async () => {}} save={vi.fn()} />
      </>,
    )
    await screen.findByText('session ready')
    expect(screen.getByText(stockNumberText())).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: stockNumberText() })).toBeNull()
    expect(screen.queryByRole('button', { name: i18n.t('offerWorkspace.vehicle.search') })).toBeNull()
    expect(screen.getAllByRole('button', { name: i18n.t('offerWorkspace.vehicle.configure') }).length).toBeGreaterThan(0)
    expect(backend.callsTo(/^\/inventory\//)).toHaveLength(0)
  })

  // KAN-920 — the vehicle search opened with «Keine Treffer» before anything was typed.
  it('the vehicle search asks for a search term before a search, not «Keine Treffer»', async () => {
    installFakeBackend([])
    const empty = { ...OFFER, vehicleSource: null, stockItemId: null, stockItemLabel: null, vehicleLabel: null } as unknown as SalesOfferRead
    renderWithProviders(<DealVehicleContainer ownerType="offer" deal={empty} patch={async () => {}} save={vi.fn()} />)

    await userEvent.setup().click(await screen.findByRole('button', { name: i18n.t('offerWorkspace.vehicle.search') }))

    expect(await screen.findByText(i18n.t('common.typeToSearch'))).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('common.noMatches'))).toBeNull()
  })

  // KAN-1270 (ADR-361): the stock picker names each car's plate beside its VIN.
  it('the stock picker shows a car\u2019s plate beside its VIN; a car without one shows its VIN alone', async () => {
    installFakeBackend([
      {
        method: 'GET',
        match: /^\/inventory\/stock-items$/,
        handler: () => ({
          items: [
            { id: 's7', stockNumber: 'S-000007', vehicleLabel: 'Seat Leon', vin: 'VSSZZZKLZMR000007', plate: 'LU 77001' },
            { id: 's8', stockNumber: 'S-000008', vehicleLabel: 'Seat Ibiza', vin: 'VSSZZZKJZMR000008', plate: null },
          ],
          nextCursor: null,
          total: 2,
          totalIsEstimate: false,
        }),
      },
    ])
    const empty = { ...OFFER, vehicleSource: null, stockItemId: null, stockItemLabel: null, vehicleLabel: null } as unknown as SalesOfferRead
    renderWithProviders(<DealVehicleContainer ownerType="offer" deal={empty} patch={async () => {}} save={vi.fn()} />)
    const user = userEvent.setup()

    await user.click(await screen.findByRole('button', { name: i18n.t('offerWorkspace.vehicle.search') }))
    await user.type(await screen.findByRole('textbox'), 'Seat')

    expect(await screen.findByText('LU 77001 · VSSZZZKLZMR000007')).toBeInTheDocument()
    expect(screen.getByText('VSSZZZKJZMR000008')).toBeInTheDocument()
  })

  for (const ownerType of ['offer', 'contract'] as const) {
    it(`${ownerType === 'offer' ? 'offer workspace' : 'pending contract'}: «Lagernummer» beside the car, opening the stock detail`, async () => {
      const onOpenStockItem = vi.fn()
      installFakeBackend([])
      const deal = (ownerType === 'offer' ? OFFER : { ...CONTRACT, status: 'pending' }) as SalesOfferRead
      renderWithProviders(
        <DealVehicleContainer ownerType={ownerType} deal={deal} patch={async () => {}} save={vi.fn()} onOpenStockItem={onOpenStockItem} />,
      )

      expect(screen.getByText('Seat Leon')).toBeInTheDocument()
      expect(screen.getByText('Lagernummer S-000042')).toBeInTheDocument()
      await userEvent.setup().click(await screen.findByRole('button', { name: stockNumberText() }))
      expect(onOpenStockItem).toHaveBeenCalledTimes(1)
    })
  }

  it('a manual car shows no stock number', () => {
    installFakeBackend([])
    const manual = { ...OFFER, vehicleSource: 'manual', stockItemId: null, stockItemLabel: null } as unknown as SalesOfferRead
    renderWithProviders(<DealVehicleContainer ownerType="offer" deal={manual} patch={async () => {}} save={vi.fn()} />)

    expect(screen.getByText('Seat Leon')).toBeInTheDocument()
    expect(screen.queryByTestId('deal-stock-number')).not.toBeInTheDocument()
  })
})

describe('the sent offer and the signed contract show it in their header (KAN-570)', () => {
  it('sent offer: beside the car, the stock detail opens as an overlay', async () => {
    const backend = installFakeBackend([
      { match: /^\/sales\/offers\/o1$/, handler: () => OFFER },
      { match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/sales\/offers\/o1\/versions$/, handler: () => ({ items: [] }) },
    ])
    renderWithProviders(<OfferDetailContent offerId="o1" embedded />)

    expect(await screen.findByText('Lagernummer S-000042')).toBeInTheDocument()
    await opensTheStockDetail(backend)
  })

  it('signed contract: beside the car, the stock detail opens as an overlay', async () => {
    const backend = installFakeBackend([
      { match: /^\/sales\/contracts\/k1$/, handler: () => CONTRACT },
      { match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [] }) },
    ])
    renderWithProviders(
      <Routes>
        <Route path="/sales/contracts/:id" element={<ContractDetailPage />} />
      </Routes>,
      { route: '/sales/contracts/k1' },
    )

    expect(await screen.findByText('Lagernummer S-000042')).toBeInTheDocument()
    await opensTheStockDetail(backend)
  })

  it('in French too', async () => {
    await i18n.changeLanguage('fr')
    installFakeBackend([
      { match: /^\/sales\/offers\/o1$/, handler: () => OFFER },
      { match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/sales\/offers\/o1\/versions$/, handler: () => ({ items: [] }) },
    ])
    renderWithProviders(<OfferDetailContent offerId="o1" embedded />)

    expect(await screen.findByText('N° de stock S-000042')).toBeInTheDocument()
  })
})

describe('the Sales grid offers the stock number as a column, hidden by default (KAN-570)', () => {
  it('not shown until picked in the column panel, then shown per row', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      {
        match: /^\/sales\/deals$/,
        handler: () => ({
          items: [
            {
              id: 'd-1', entityType: 'contract', number: 'V-2026-0001', status: 'pending', offerId: null, offerNumber: null,
              contractId: 'c-1', contractNumber: 'V-2026-0001', contactId: null, contactLabel: 'Ursula Vogt',
              contactLocality: null, vehicleLabel: 'VW Golf', stockItemLabel: STOCK, ownerUserId: null, ownerLabel: null,
              grossPrice: '25000.00', margin: null, documentsCount: 0, createdAt: '2026-10-01T10:00:00Z',
              updatedAt: '2026-10-02T10:00:00Z',
            },
          ],
          nextCursor: null,
          total: 1,
          totalIsEstimate: false,
        }),
      },
    ])
    renderWithProviders(<SalesListPage />, { route: '/sales' })
    await screen.findByText('VW Golf')
    const header = i18n.t('salesList.columns.stockNumber')
    expect(screen.queryByRole('columnheader', { name: new RegExp(header) })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: i18n.t('common.gridToolbar.view') }))
    await user.click(screen.getByRole('checkbox', { name: new RegExp(`^${header}$`) }))

    expect(await screen.findByRole('columnheader', { name: new RegExp(header) })).toBeInTheDocument()
    expect(screen.getByText(STOCK)).toBeInTheDocument()
  })
})
