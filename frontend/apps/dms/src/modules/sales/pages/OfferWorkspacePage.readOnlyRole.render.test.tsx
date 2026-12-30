// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_GATED_CAPABILITIES, installFakeBackend, readerSession } from '../../../test/fakeBackend'
import { contact } from '../../../test/fixtures'
import type { SalesOfferRead } from '../../../api/types'
import { OfferWorkspacePage } from './OfferWorkspacePage'

// KAN-1818 (ADR-104; KAN-1649's sibling) — the draft offer followed only `readOnly`, the offer's state, so a
// role that reads offers and may not write them (`sales_offers`: the auditor, parts) was offered every input
// and action of the workspace, each refused at the save. It now reads the values as text, as the contract
// page does, and «Offerte generieren» is not drawn.

const DRAFT = {
  id: 'o1',
  offerNumber: 'ANG-2026-0007',
  status: 'draft',
  contactId: 'cust-1',
  contactLabel: 'Ursula Vogt',
  ownerUserId: 'u-7',
  ownerLabel: 'Sara Seller',
  vehicleSource: 'stock',
  stockItemId: 's1',
  stockItemLabel: 'V-000123',
  vehicleLabel: 'Seat Leon',
  vehicleSnapshotFrozenAt: '2026-10-10T08:05:00Z',
  vehicleChangedAt: '2026-10-11T08:05:00Z',
  vehicleChangedFields: ['listPrice'],
  vehicleCondition: 'new',
  basePrice: '30000.00',
  optionsTotal: '1200.00',
  listPrice: '31200.00',
  accessoriesTotal: '450.00',
  totalBeforeDiscount: '31650.00',
  discountType: 'percent',
  discountValue: '5.00',
  discountAmount: '1582.50',
  grossPrice: '30067.50',
  tradeInLabel: 'VW Polo',
  tradeInVin: 'WVWZZZ1KZAW123456',
  tradeInValue: '8000.00',
  financing: 'leasing',
  leasingDownPayment: '5000.00',
  leasingTermMonths: 48,
  leasingKmPerYear: 15000,
  liveContractId: null,
  liveContractNumber: null,
  containers: [],
  version: 3,
} as unknown as SalesOfferRead

const line = (id: string, kind: string, label: string, included = true) => ({
  id, kind, code: id, label, labelDe: null, labelFr: null, labelIt: null, labelEn: null,
  unitPrice: '450.00', quantity: 1, included, discountType: null, discountValue: null, discountSuppressedReason: null,
})

function renderDraft(writable: string[]) {
  const backend = installFakeBackend([
    readerSession({}, { writableCapabilities: writable }),
    { method: 'GET', match: /^\/sales\/offers\/o1$/, handler: () => DRAFT },
    {
      match: /^\/sales\/offers\/o1\/line-items$/,
      handler: () => ({ items: [line('opt-1', 'factory_option', 'Panoramadach'), line('acc-1', 'accessory', 'Winterräder')] }),
    },
    { match: /^\/contacts\/cust-1$/, handler: () => contact({ id: 'cust-1', firstName: 'Ursula', lastName: 'Vogt' }) },
    { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [{ id: 'u-7', label: 'Sara Seller' }] }) },
    { match: /^\/integrations\/capabilities\/packages$/, handler: () => ({ capabilityCode: 'packages', granted: true }) },
    { match: /^\/sales\/offers\/drafts/, handler: () => ({ items: [] }) },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/sales/offers/:id" element={<OfferWorkspacePage />} />
    </Routes>,
    { route: '/sales/offers/o1' },
  )
  return backend
}

const t = (key: string) => i18n.t(key)
const button = (key: string) => screen.queryByRole('button', { name: t(key) })
const NOT_OFFERS = ALL_GATED_CAPABILITIES.filter((c) => c !== 'sales_offers')

/** Every write the draft offers, by the text on it. */
const WRITES = [
  'offerWorkspace.continue',
  'offerWorkspace.vehicleChanged.refresh',
  'offerWorkspace.vehicleChanged.dismiss',
  'offerWorkspace.contact.change',
  'offerWorkspace.contact.remove',
  'offerWorkspace.vehicle.change',
  'offerWorkspace.vehicle.remove',
  'offerWorkspace.lineItems.add',
  'common.remove',
  'offerWorkspace.tradeIn.change',
  'offerWorkspace.tradeIn.remove',
]

const loaded = () => screen.findByText('Winterräder')

describe('a draft offer read by a role that may not write offers (KAN-1818)', () => {
  it('offers every write with the right, as before', async () => {
    renderDraft(ALL_GATED_CAPABILITIES)
    await loaded()
    for (const key of WRITES) expect(button(key), key).not.toBeNull()
    expect(screen.getByRole('textbox', { name: t('offerWorkspace.pricing.discountValue') })).toBeTruthy()
    expect(screen.getByRole('checkbox', { name: 'Panoramadach' })).toBeTruthy()
    expect(button('common.moreActions')).not.toBeNull()
  })

  it.each([
    ['the auditor, who writes nothing', [] as string[]],
    ['a role that may write everything else', NOT_OFFERS],
  ])('offers no write and no input to %s', async (_who, writable) => {
    renderDraft(writable)
    await loaded()
    for (const key of WRITES) expect(button(key), key).toBeNull()
    // No field to type in, tick or choose from.
    for (const role of ['textbox', 'checkbox', 'combobox', 'spinbutton']) expect(screen.queryAllByRole(role), role).toEqual([])
    // The way out stays: it only leaves.
    expect(button('offerWorkspace.continueLater')).not.toBeNull()
  })

  it('draws no «⋯» for the auditor; one who writes contracts keeps only «Vertrag erstellen» there', async () => {
    renderDraft([])
    await loaded()
    expect(button('common.moreActions')).toBeNull()
    cleanup()
    renderDraft(NOT_OFFERS)
    await loaded()
    await userEvent.click(screen.getByRole('button', { name: t('common.moreActions') }))
    const entries = (await screen.findAllByRole('menuitem')).map((item) => item.textContent)
    expect(entries).toEqual([expect.stringContaining(t('offerDetail.actions.createContract'))])
  })

  it('shows the same values as text', async () => {
    renderDraft([])
    await loaded()
    const page = document.body.textContent ?? ''
    for (const value of ['Sara Seller', 'Seat Leon', '5 %', 'Panoramadach', 'Winterräder', 'VW Polo', '48']) {
      expect(page, value).toContain(value)
    }
    const digits = page.replace(/[^\d.]/g, '')
    for (const figure of ['5000.00', '15000']) expect(digits, figure).toContain(figure)
    expect(screen.getByTestId('vehicle-changed-banner')).toBeTruthy()
  })

  it('keeps what only reads: the buyer and the stock car', async () => {
    const backend = renderDraft([])
    await loaded()
    expect(screen.getByRole('button', { name: /V-000123/ })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Ursula Vogt' })).toBeTruthy()
    // A list of sellers nobody can choose from is not read.
    expect(backend.callsTo(/^\/contacts\/advisor-options$/)).toEqual([])
  })
})
