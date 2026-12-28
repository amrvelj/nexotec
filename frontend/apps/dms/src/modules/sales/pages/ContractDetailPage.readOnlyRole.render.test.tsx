// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import de from '../../../i18n/locales/de/contractDetail.json'
import en from '../../../i18n/locales/en/contractDetail.json'
import fr from '../../../i18n/locales/fr/contractDetail.json'
import it_ from '../../../i18n/locales/it/contractDetail.json'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_GATED_CAPABILITIES, installFakeBackend, readerSession, status } from '../../../test/fakeBackend'
import { contact } from '../../../test/fixtures'
import type { SalesContractRead } from '../../../api/types'
import { ContractDetailPage } from './ContractDetailPage'

// KAN-1649 (ADR-104) — a role that reads contracts and may not write them (`sales_contracts`: the
// auditor, parts) was offered every action and input of one, each refused with 403. It now reads the
// same figures as text, and what only reads stays: the buyer's record, the stock car, a document.

const PENDING = {
  id: 'k1',
  contractNumber: 'C-000007',
  offerId: 'o1',
  offerNumber: 'O-000007',
  status: 'pending',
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
  payable: '22067.50',
  depositAmount: '2000.00',
  depositDueDate: '2026-12-31',
  tradeInLabel: 'VW Polo',
  tradeInVin: 'WVWZZZ1KZAW123456',
  tradeInValue: '8000.00',
  financing: 'leasing',
  leasingDownPayment: '5000.00',
  leasingTermMonths: 48,
  leasingKmPerYear: 15000,
  isInvoiceable: false,
  isLegacy: false,
  containers: [],
  version: 3,
} as unknown as SalesContractRead

const line = (id: string, kind: string, label: string, included = true) => ({
  id, kind, code: id, label, labelDe: null, labelFr: null, labelIt: null, labelEn: null,
  unitPrice: '450.00', quantity: 1, included, discountType: null, discountValue: null, discountSuppressedReason: null,
})

const DOCUMENT = {
  id: 'd1', ownerType: 'contract', ownerId: 'k1', version: 1, correspondenceLanguage: 'de',
  renderedAt: '2026-10-10T09:00:00Z', lastDelivery: null,
}

const TERMS = {
  terms: [
    {
      slot: 'warranty', code: 'standard', text: 'Zwei Jahre Garantie.', chosenUnavailable: false,
      choices: [
        { code: 'standard', titles: { de: 'Werksgarantie' }, isSample: false },
        { code: 'none', titles: { de: 'Keine Garantie' }, isSample: false },
      ],
    },
  ],
}

function renderContract(writable: string[], over: Partial<SalesContractRead> = {}, terms: unknown = TERMS) {
  const backend = installFakeBackend([
    readerSession({}, { writableCapabilities: writable }),
    { method: 'GET', match: /^\/sales\/contracts\/k1$/, handler: () => ({ ...PENDING, ...over }) },
    { match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [DOCUMENT], nextCursor: null }) },
    { match: /^\/sales\/documents\/d1\/pdf$/, handler: () => status(404, { message: 'no preview here' }) },
    { match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [] }) },
    { match: /^\/sales\/contracts\/k1\/terms$/, handler: () => terms },
    {
      match: /^\/sales\/contracts\/k1\/line-items$/,
      handler: () => ({
        items: [
          line('opt-1', 'factory_option', 'Panoramadach'),
          line('opt-2', 'factory_option', 'Anhängerkupplung', false),
          line('acc-1', 'accessory', 'Winterräder'),
        ],
      }),
    },
    { match: /^\/contacts\/cust-1$/, handler: () => contact({ id: 'cust-1', firstName: 'Ursula', lastName: 'Vogt' }) },
    { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [{ id: 'u-7', label: 'Sara Seller' }] }) },
    { match: /^\/integrations\/capabilities\/packages$/, handler: () => ({ granted: true }) },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/sales/contracts/:id" element={<ContractDetailPage />} />
    </Routes>,
    { route: '/sales/contracts/k1' },
  )
  return backend
}

const t = (key: string) => i18n.t(key)
const button = (key: string) => screen.queryByRole('button', { name: t(key) })
const NOT_CONTRACTS = ALL_GATED_CAPABILITIES.filter((c) => c !== 'sales_contracts')

/** Every write a pending contract offers, by the text on it. */
const WRITES = [
  'contractDetail.actions.confirm',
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
  'salesDocuments.generate',
]

const loaded = () => screen.findByText('Winterräder')

describe('a pending contract read by a role that may not write contracts (KAN-1649)', () => {
  it('offers every write with the right, as before', async () => {
    renderContract(ALL_GATED_CAPABILITIES)
    await loaded()
    for (const key of WRITES) expect(button(key), key).not.toBeNull()
    expect(screen.getByText(t('contractDetail.edit.title'))).toBeTruthy()
    expect(screen.getByRole('textbox', { name: t('offerWorkspace.pricing.discountValue') })).toBeTruthy()
    expect(screen.getByRole('checkbox', { name: 'Panoramadach' })).toBeTruthy()
    expect(await screen.findByRole('textbox', { name: t('contractDetail.terms.slot.warranty') })).toBeTruthy()

    await userEvent.click(screen.getByRole('button', { name: t('common.moreActions') }))
    expect(await screen.findByRole('menuitem', { name: new RegExp(t('contractDetail.actions.cancel')) })).toBeTruthy()
    expect(screen.getByRole('menuitem', { name: new RegExp(t('dealOwner.takeOver')) })).toBeTruthy()
  })

  it.each([
    ['the auditor, who writes nothing', [] as string[]],
    ['a role that may write everything else', NOT_CONTRACTS],
  ])('offers no write and no input to %s', async (_who, writable) => {
    renderContract(writable)
    await loaded()
    for (const key of WRITES) expect(button(key), key).toBeNull()
    // No empty «⋯», and no field to type in, tick or choose from.
    expect(button('common.moreActions')).toBeNull()
    await screen.findByText('Werksgarantie')
    for (const role of ['textbox', 'checkbox', 'combobox', 'spinbutton']) expect(screen.queryAllByRole(role), role).toEqual([])
    // The section's invitation to complete the contract goes with its inputs, the terms' to choose too.
    expect(screen.queryByText(t('contractDetail.edit.title'))).toBeNull()
    expect(screen.queryByText(t('contractDetail.terms.hint'))).toBeNull()
    // The change is said, but not that the price is fixed: somebody else can still change this contract.
    for (const key of ['readOnly', 'readOnlyContract']) expect(screen.queryByText(t(`offerWorkspace.vehicleChanged.${key}`)), key).toBeNull()
  })

  it('shows the same values as text', async () => {
    renderContract([])
    await loaded()
    const page = document.body.textContent ?? ''
    for (const value of [
      'Sara Seller', 'Seat Leon', '5 %', 'Panoramadach', 'Winterräder', '31.12.2026',
      'VW Polo', 'WVWZZZ1KZAW123456', '48', 'Zwei Jahre Garantie.',
    ]) {
      expect(page, value).toContain(value)
    }
    const digits = page.replace(/[^\d.]/g, '')
    for (const figure of ['2000.00', '5000.00', '15000']) expect(digits, figure).toContain(figure)
    // An option taken off the car reads as taken off, without its tick box.
    expect(screen.getByText('Anhängerkupplung').closest('s')).not.toBeNull()
    expect(screen.getByText('Panoramadach').closest('s')).toBeNull()
    // The change in stock is still said.
    expect(screen.getByTestId('vehicle-changed-banner')).toBeTruthy()
  })

  it('says that a chosen text is no longer offered, and asks only a role that may to choose another', async () => {
    const [warranty] = TERMS.terms
    const withdrawn = { terms: [{ ...warranty, code: 'withdrawn', text: null, chosenUnavailable: true }] }
    renderContract([], {}, withdrawn)
    expect(await screen.findByText(t('contractDetail.terms.noLongerListed'))).toBeTruthy()
    expect(screen.queryByText(t('contractDetail.terms.unavailable'))).toBeNull()
  })

  it('keeps what only reads: the buyer, the stock car, the document', async () => {
    const backend = renderContract([])
    await loaded()
    expect(screen.getByRole('button', { name: /V-000123/ })).toBeTruthy()
    expect(screen.getByRole('button', { name: new RegExp(i18n.t('salesDocuments.documentNumber', { n: 1 })) })).toBeTruthy()
    // A list of sellers nobody can choose from is not read.
    expect(backend.callsTo(/^\/contacts\/advisor-options$/)).toEqual([])
    await userEvent.click(screen.getByRole('button', { name: 'Ursula Vogt' }))
    expect(await screen.findByRole('dialog')).toBeTruthy()
  })

  it('names what is missing without a link to a field that is not there', async () => {
    renderContract([], { contactId: null, contactLabel: null, vehicleSource: null, vehicleLabel: null, stockItemId: null, stockItemLabel: null, vehicleSnapshotFrozenAt: null, grossPrice: null })
    const missing = await screen.findByTestId('contract-missing')
    expect(missing.textContent).toContain(t('contractDetail.missing.buyer'))
    expect(within(missing).queryAllByRole('button')).toEqual([])
  })

  // KAN-1841: sending a contract is an act of the sale.
  it('may open a document but not send it, although the send dialog is open to that role (parts)', async () => {
    renderContract(['contact_send_dialog', 'parts'])
    await loaded()
    await screen.findByRole('button', { name: new RegExp(i18n.t('salesDocuments.documentNumber', { n: 1 })) })
    expect(button('salesDocuments.send.action')).toBeNull()
    expect(button('salesDocuments.generate')).toBeNull()
    expect(button('contractDetail.actions.confirm')).toBeNull()
  })
})

describe('a contract past editing, read without the right (KAN-1649)', () => {
  it.each(['confirmed', 'invoiced', 'cancelled'])('has no primary, no «⋯» and no input when %s', async (contractStatus) => {
    renderContract([], { status: contractStatus, signedAt: '2026-10-12T08:00:00Z' } as Partial<SalesContractRead>)
    await screen.findByText('Seat Leon')
    await screen.findByText(t('salesDocuments.title'))
    expect(button('contractDetail.actions.requestInvoice')).toBeNull()
    expect(button('contractDetail.actions.confirm')).toBeNull()
    expect(button('common.moreActions')).toBeNull()
    expect(button('salesDocuments.generate')).toBeNull()
    expect(screen.queryByText(t('salesDocuments.contractCancelled'))).toBeNull()
    expect(screen.queryAllByRole('textbox')).toEqual([])
  })
})

// KAN-1843 (Anto, 28.12.2026) — the deal of a cancelled contract went back to its offer, which a draft's
// absence from every list would hide.
describe('the way from a cancelled contract back to its offer (KAN-1843)', () => {
  const link = () => screen.queryByRole('link', { name: i18n.t('contractDetail.openOffer', { offerNumber: 'O-000007' }) })
  const shown = async (writable: string[], over: Partial<SalesContractRead>) => {
    renderContract(writable, over)
    await screen.findByText(t('salesDocuments.title'))
  }
  const cancelled = { status: 'cancelled' } as Partial<SalesContractRead>

  it.each([
    ['who may write contracts', ALL_GATED_CAPABILITIES],
    ['who only reads', [] as string[]],
  ])('links to the offer by its number for %s', async (_who, writable) => {
    await shown(writable, cancelled)
    expect(link()).toHaveAttribute('href', '/sales/offers/o1')
  })

  it('has no link when no offer was there', async () => {
    await shown(ALL_GATED_CAPABILITIES, { ...cancelled, offerId: null, offerNumber: null })
    expect(screen.queryAllByRole('link').filter((a) => a.getAttribute('href')?.startsWith('/sales/offers'))).toEqual([])
  })

  it.each(['pending', 'confirmed', 'invoiced'])('has none while the contract is %s', async (contractStatus) => {
    await shown(ALL_GATED_CAPABILITIES, { status: contractStatus } as Partial<SalesContractRead>)
    expect(link()).toBeNull()
  })

  it('is worded in the four languages', () => {
    expect([de, fr, it_, en].map((texts) => texts.openOffer.replace('{{offerNumber}}', 'O-000007'))).toEqual([
      'Offerte O-000007 öffnen', 'Ouvrir l’offre O-000007', 'Apri l’offerta O-000007', 'Open offer O-000007',
    ])
  })
})
