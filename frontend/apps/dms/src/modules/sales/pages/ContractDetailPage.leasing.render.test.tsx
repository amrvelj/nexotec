// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { contact } from '../../../test/fixtures'
import type { ContactRead, SalesContractRead } from '../../../api/types'
import { ContractDetailPage } from './ContractDetailPage'

// KAN-943 — a contract made from a leasing offer carries the offer's three
// leasing figures. While pending they are shown and edited in the same
// Leasing container the offer workspace uses, saved through the contract's
// own PATCH with its If-Match, and «Vertrag bestätigen» waits for a figure
// still in its debounce; a signed contract shows them read-only.

const LEASING_CONTRACT: SalesContractRead = {
  id: 'k1',
  contractNumber: 'C-000043',
  offerId: 'o1',
  offerNumber: 'O-000043',
  status: 'pending',
  contactId: 'cust-1',
  contactLabel: 'Ursula Vogt',
  contactLocality: null,
  vehicleSource: 'manual',
  stockItemId: null,
  vehicleLabel: 'Volkswagen ID.4 Pro',
  configurationId: null,
  configurationLabel: null,
  manualVehicleCondition: 'new',
  manualBasePrice: '52000.00',
  vehicleSnapshotFrozenAt: '2026-12-09T08:05:00Z',
  basePrice: '52000.00',
  optionsTotal: '0.00',
  listPrice: '52000.00',
  accessoriesTotal: '0.00',
  totalBeforeDiscount: '52000.00',
  discountType: null,
  discountValue: null,
  discountAmount: '0.00',
  grossPrice: '52000.00',
  costBasis: null,
  margin: null,
  tradeInVehicleId: null,
  tradeInLabel: null,
  tradeInVin: null,
  tradeInConfigurationId: null,
  tradeInValuationId: null,
  tradeInValue: null,
  tradeInPurchasePrice: null,
  payable: '52000.00',
  financing: 'leasing',
  leasingDownPayment: '5000.00',
  leasingTermMonths: 48,
  leasingKmPerYear: 15000,
  reservationId: null,
  signedAt: null,
  deliveryDate: null,
  isInvoiceable: false,
  invoiceRequestedAt: null,
  isLegacy: false,
  invoiceRef: null,
  cancelledReason: null,
  containers: [
    { id: 'contact', requirement: 'required', status: 'complete' },
    { id: 'vehicle', requirement: 'required', status: 'complete' },
    { id: 'pricing', requirement: 'required', status: 'complete' },
    { id: 'trade_in', requirement: 'optional', status: 'not_started' },
  ],
  vehicleCondition: 'new',
  version: 3,
  createdAt: '2026-12-09T08:00:00Z',
  updatedAt: '2026-12-09T08:05:00Z',
}

// A buyer with a domicile address: «Vertrag bestätigen» is enabled for it (D-20).
const ADDRESS = {
  id: 'a1', addressType: 'domicile', addressStreet: 'Bahnhofstrasse', addressLine2: null, addressHouseNumber: '1',
  addressPostalCode: '8001', addressLocality: 'Zürich', addressCountry: 'CH', isPrimary: true,
} as unknown as NonNullable<ContactRead['address']>

function renderPage() {
  renderWithProviders(
    <Routes>
      <Route path="/sales/contracts/:id" element={<ContractDetailPage />} />
    </Routes>,
    { route: '/sales/contracts/k1' },
  )
}

const baseRoutes = (contract: () => SalesContractRead) => [
  { method: 'GET', match: /^\/sales\/contracts\/k1$/, handler: () => contract() },
  { match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [] as unknown[], nextCursor: null }) },
  { match: /^\/sales\/contracts\/k1\/line-items$/, handler: () => ({ items: [] as unknown[] }) },
  { match: /^\/integrations\/capabilities\/packages$/, handler: () => ({ capabilityCode: 'packages', granted: true }) },
  { match: /^\/contacts\/cust-1$/, handler: () => contact({ id: 'cust-1', firstName: 'Ursula', lastName: 'Vogt', address: ADDRESS }) },
]

describe('ContractDetailPage — the leasing figures travel from the offer (KAN-943)', () => {
  it('shows the three figures of a pending leasing contract in the Leasing container', async () => {
    installFakeBackend(baseRoutes(() => LEASING_CONTRACT))
    renderPage()

    const edit = await screen.findByTestId('contract-edit')
    expect(within(edit).getByText(i18n.t('offerContainers.leasing'))).toBeInTheDocument()
    expect(within(edit).getByRole('textbox', { name: i18n.t('offerWorkspace.leasing.termMonths') })).toHaveValue('48')
    expect(within(edit).getByRole('textbox', { name: i18n.t('offerWorkspace.leasing.kmPerYear') })).toHaveValue('15000')
    expect(
      (within(edit).getByRole('textbox', { name: i18n.t('offerWorkspace.leasing.downPayment') }) as HTMLInputElement).value,
    ).toContain("5'000")
  })

  it('saves an edited term on the contract with its If-Match, and Confirm waits for it', async () => {
    let current = LEASING_CONTRACT
    const backend = installFakeBackend([
      {
        method: 'PATCH',
        match: /^\/sales\/contracts\/k1$/,
        handler: (req) => {
          current = { ...current, ...(req.body as object), version: current.version + 1 }
          return current
        },
      },
      ...baseRoutes(() => current),
    ])
    renderPage()

    const confirm = await screen.findByRole('button', { name: i18n.t('contractDetail.actions.confirm') })
    // Give the buyer's record time to arrive; the action stays enabled.
    await new Promise((resolve) => setTimeout(resolve, 50))
    expect(confirm).toBeEnabled()

    const term = screen.getByRole('textbox', { name: i18n.t('offerWorkspace.leasing.termMonths') })
    fireEvent.change(term, { target: { value: '36' } })
    // Within the debounce the term is unsaved: nothing is signed over it.
    expect(screen.getByRole('button', { name: i18n.t('contractDetail.actions.confirm') })).toBeDisabled()

    await waitFor(() => expect(backend.callsTo(/^\/sales\/contracts\/k1$/, 'PATCH')).toHaveLength(1), { timeout: 2000 })
    const [call] = backend.callsTo(/^\/sales\/contracts\/k1$/, 'PATCH')
    expect(call.headers.get('If-Match')).toBe(String(LEASING_CONTRACT.version))
    expect(call.body).toEqual({ leasingTermMonths: 36 })
    expect(backend.callsTo(/^\/sales\/offers/)).toHaveLength(0)
    await waitFor(() => expect(screen.getByRole('button', { name: i18n.t('contractDetail.actions.confirm') })).toBeEnabled())
  })

  it('a confirmed leasing contract shows its figures read-only', async () => {
    installFakeBackend(baseRoutes(() => ({ ...LEASING_CONTRACT, status: 'confirmed', signedAt: '2026-12-09T09:00:00Z' })))
    renderPage()

    const term = await screen.findByRole('textbox', { name: i18n.t('offerWorkspace.leasing.termMonths') })
    expect(term).toHaveValue('48')
    expect(term).toBeDisabled()
    expect(screen.getByRole('textbox', { name: i18n.t('offerWorkspace.leasing.downPayment') })).toBeDisabled()
    expect(screen.getByRole('textbox', { name: i18n.t('offerWorkspace.leasing.kmPerYear') })).toBeDisabled()
    expect(screen.queryByTestId('contract-edit')).not.toBeInTheDocument()
  })

  it('a confirmed cash contract shows no Leasing container', async () => {
    installFakeBackend(
      baseRoutes(() => ({
        ...LEASING_CONTRACT,
        status: 'confirmed',
        signedAt: '2026-12-09T09:00:00Z',
        financing: 'cash',
        leasingDownPayment: null,
        leasingTermMonths: null,
        leasingKmPerYear: null,
      })),
    )
    renderPage()

    expect(await screen.findByRole('button', { name: i18n.t('contractDetail.actions.requestInvoice') })).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('offerContainers.leasing'))).not.toBeInTheDocument()
  })
})
