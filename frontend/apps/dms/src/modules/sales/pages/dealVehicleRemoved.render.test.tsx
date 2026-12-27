// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status } from '../../../test/fakeBackend'
import type { SalesContractRead, SalesOfferRead } from '../../../api/types'
import { ContractDetailPage } from './ContractDetailPage'
import { OfferDetailContent } from './OfferDetailPage'
import { OfferWorkspacePage } from './OfferWorkspacePage'
import { SalesListPage } from './SalesListPage'

// KAN-926 (Anto, 2026-12-11: «Delete anyway; the open offers and pending contracts get the flag
// «Fahrzeug nicht mehr im Lager»») — the draft, the sent offer, the pending contract and the Sales
// list say it; the stock number leads to no car any more; the confirmation is refused in words.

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

const REMOVED = '2026-12-20T10:00:00Z'
const CAR = {
  vehicleSource: 'stock', stockItemId: 's1', stockItemLabel: 'S-000042', vehicleLabel: 'Seat Leon',
  vehicleRemovedFromStockAt: REMOVED, vehicleChangedAt: null, vehicleChangedFields: null,
}
const OFFER = {
  id: 'o1', offerNumber: 'ANG-2026-0001', version: 4, contactId: null, contactLabel: null, containers: [],
  liveContractId: null, liveContractNumber: null, ownerUserId: null, ownerLabel: null, ...CAR,
} as unknown as SalesOfferRead
const CONTRACT = {
  id: 'k1', contractNumber: 'C-000001', offerNumber: null, status: 'pending', version: 3, contactId: 'cust-1',
  contactLabel: 'Ursula Vogt', grossPrice: '32000.00', tradeInValue: null, payable: null, margin: null, financing: null,
  signedAt: null, vehicleSnapshotFrozenAt: '2026-12-10T10:00:00Z', ...CAR,
} as unknown as SalesContractRead

const title = () => i18n.t('offerWorkspace.vehicleRemoved.title')

/** The number stands there as plain text: there is no car left to open. */
function expectNoLinkToTheCar() {
  expect(screen.getByTestId('deal-stock-number')).toHaveTextContent('S-000042')
  expect(screen.queryByRole('button', { name: i18n.t('offerWorkspace.vehicle.stockNumber', { stockNumber: 'S-000042' }) })).toBeNull()
}

function installOffer(offer: SalesOfferRead) {
  return installFakeBackend([
    { match: /^\/sales\/offers\/o1$/, handler: () => offer },
    { match: /^\/sales\/offers\/o1\/line-items$/, handler: () => ({ items: [] }) },
    { match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/sales\/offers\/o1\/versions$/, handler: () => ({ items: [] }) },
    { match: /^\/integrations\/capabilities\//, handler: () => ({ capabilityCode: 'x', granted: false }) },
  ])
}

function installContract(refuse?: () => unknown) {
  return installFakeBackend([
    { match: /^\/sales\/contracts\/k1$/, handler: () => CONTRACT },
    { match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [] }) },
    {
      match: /^\/sales\/contracts\/k1\/handover$/,
      handler: () => ({ contractId: 'k1', deliveryDate: null, deliveryTime: null, deliveryTentative: false, version: 1, updatedAt: null }),
    },
    ...(refuse ? [{ method: 'POST', match: /^\/sales\/contracts\/k1\/confirm$/, handler: refuse }] : []),
  ])
}

function renderContract() {
  renderWithProviders(
    <Routes>
      <Route path="/sales/contracts/:id" element={<ContractDetailPage />} />
    </Routes>,
    { route: '/sales/contracts/k1' },
  )
}

afterEach(async () => {
  cleanup()
  await i18n.changeLanguage('de')
})

describe('«Fahrzeug nicht mehr im Lager» on a deal (KAN-926)', () => {
  it.each(['de', 'fr', 'it', 'en'] as const)('the draft offer says it and asks for another car (%s)', async (language) => {
    await i18n.changeLanguage(language)
    installOffer({ ...OFFER, status: 'draft' } as SalesOfferRead)
    renderWithProviders(
      <Routes>
        <Route path="/sales/offers/:id" element={<OfferWorkspacePage />} />
      </Routes>,
      { route: '/sales/offers/o1' },
    )
    expect(await screen.findByText(title())).toBeInTheDocument()
    expect(screen.getByText(i18n.t('offerWorkspace.vehicleRemoved.chooseAnother'))).toBeInTheDocument()
    expectNoLinkToTheCar()
  })

  it('the sent offer says it without asking for what it cannot do', async () => {
    installOffer({ ...OFFER, status: 'open' } as SalesOfferRead)
    renderWithProviders(<OfferDetailContent offerId="o1" embedded />)
    expect(await screen.findByText(title())).toBeInTheDocument()
    expect(screen.getByText(i18n.t('offerWorkspace.vehicleRemoved.body'))).toBeInTheDocument()
    expectNoLinkToTheCar()
  })

  it('the pending contract says it and asks for another car', async () => {
    installContract()
    renderContract()
    expect(await screen.findByText(title())).toBeInTheDocument()
    expect(screen.getByText(i18n.t('offerWorkspace.vehicleRemoved.chooseAnother'))).toBeInTheDocument()
    expectNoLinkToTheCar()
  })

  it('the refused confirmation names the deleted car', async () => {
    const user = userEvent.setup()
    const backend = installContract(() =>
      status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'vehicle_removed_from_stock', stockItemId: 's1' } } }),
    )
    renderContract()
    await user.click(await screen.findByRole('button', { name: i18n.t('contractDetail.actions.confirm') }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('contractDetail.confirmDialog.title') })
    await user.click(within(dialog).getByRole('button', { name: i18n.t('contractDetail.confirmDialog.submit') }))

    await waitFor(() => expect(backend.callsTo(/\/confirm$/, 'POST')).toHaveLength(1))
    await waitFor(() =>
      expect(screen.getAllByRole('alert').some((a) => a.textContent?.includes(i18n.t('apiRefusal.reasons.vehicle_removed_from_stock')))).toBe(true),
    )
  })
})

describe('the Sales list (KAN-926)', () => {
  const deal = (over: Record<string, unknown>) => ({
    id: 'd-1', entityType: 'offer', number: 'O-2026-0001', status: 'open', offerId: 'o-1', offerNumber: 'O-2026-0001', contractId: null,
    contractNumber: null, contactId: null, contactLabel: 'Ursula Vogt', contactLocality: null, vehicleLabel: 'VW Golf', ownerUserId: null,
    ownerLabel: null, grossPrice: '25000.00', margin: null, documentsCount: 0, vehicleChangedAt: null, vehicleRemovedFromStockAt: null,
    version: 1, createdAt: '2026-10-01T10:00:00Z', updatedAt: '2026-10-02T10:00:00Z', ...over,
  })

  it('marks a deal whose car was deleted «Nicht mehr im Lager», also one whose car had changed before', async () => {
    installFakeBackend([
      {
        match: /^\/sales\/deals$/,
        handler: () => ({
          items: [
            deal({ vehicleRemovedFromStockAt: REMOVED, vehicleChangedAt: '2026-12-19T10:00:00Z' }),
            deal({ id: 'd-2', number: 'O-2026-0002', offerId: 'o-2', vehicleChangedAt: '2026-12-19T10:00:00Z' }),
          ],
          nextCursor: null, total: 2, totalIsEstimate: false,
        }),
      },
    ])
    renderWithProviders(<SalesListPage />, { route: '/sales' })
    const grid = within(await screen.findByRole('table'))
    const row = async (number: string) => within((await grid.findByText(number)).closest('[role="row"]') as HTMLElement)
    expect((await row('O-2026-0001')).getByText('Nicht mehr im Lager')).toBeInTheDocument()
    expect((await row('O-2026-0001')).queryByText('Fahrzeug geändert')).toBeNull()
    expect((await row('O-2026-0002')).getByText('Fahrzeug geändert')).toBeInTheDocument()
  })
})
