// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { contact } from '../../../test/fixtures'
import type { ContactRead, SalesContractRead } from '../../../api/types'
import { ContractDetailPage } from './ContractDetailPage'

// KAN-1330 (4): what a pending contract still needs before «Vertrag bestätigen» stood only in the
// disabled button's hover text, one item at a time. It stands on the page, every item at once,
// each a link to where it is fixed.

const t = (key: string) => i18n.t(key)

const READY = {
  id: 'k1', contractNumber: 'C-000001', offerNumber: null, status: 'pending', version: 3,
  contactId: 'cust-1', contactLabel: 'Ursula Vogt', vehicleSource: 'manual', vehicleLabel: 'Seat Leon',
  grossPrice: '32000.00', basePrice: '32000.00', vehicleSnapshotFrozenAt: '2026-12-01T09:00:00Z',
  tradeInValue: null, payable: null, margin: null, financing: null, signedAt: null, containers: [],
} as unknown as SalesContractRead

const ADDRESS = {
  id: 'a1', addressType: 'domicile', addressStreet: 'Bahnhofstrasse', addressLine2: null, addressHouseNumber: '1',
  addressPostalCode: '8001', addressLocality: 'Zürich', addressCountry: 'CH', isPrimary: true,
} as unknown as NonNullable<ContactRead['address']>

const BLOCKED_TERM = { slot: 'warranty', code: 'w1', text: null, chosenCode: 'w1', chosenUnavailable: true, choices: [] }

function renderContract(contract: SalesContractRead, buyer: ContactRead = contact({ id: 'cust-1', address: ADDRESS }), terms: unknown[] = []) {
  installFakeBackend([
    { method: 'GET', match: /^\/sales\/contracts\/k1$/, handler: () => contract },
    { match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [] }) },
    { match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [] }) },
    { method: 'GET', match: /^\/sales\/contracts\/k1\/terms$/, handler: () => ({ terms }) },
    { match: /^\/contacts\/cust-1$/, handler: () => buyer },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/sales/contracts/:id" element={<ContractDetailPage />} />
    </Routes>,
    { route: '/sales/contracts/k1' },
  )
}

const line = () => screen.findByTestId('contract-missing')
const part = (id: string) => document.querySelector<HTMLElement>(`[data-contract-part="${id}"]`)!

const scrolled: Element[] = []
beforeEach(() => {
  scrolled.length = 0
  Element.prototype.scrollIntoView = function (this: Element) {
    scrolled.push(this)
  }
})
afterEach(async () => {
  vi.restoreAllMocks()
  Reflect.deleteProperty(Element.prototype, 'scrollIntoView')
  await i18n.changeLanguage('de')
})

describe('ContractDetailPage — what is missing stands on the page (KAN-1330)', () => {
  for (const lng of ['de', 'fr', 'it', 'en'] as const) {
    it(`an empty contract names buyer, vehicle and price at once (${lng})`, async () => {
      await i18n.changeLanguage(lng)
      renderContract({ ...READY, contactId: null, contactLabel: null, vehicleSource: null, vehicleLabel: null, grossPrice: null, basePrice: null, vehicleSnapshotFrozenAt: null } as SalesContractRead)
      const missing = await line()
      expect(missing).toHaveTextContent(t('contractDetail.missing.title'))
      expect(within(missing).getAllByRole('button').map((link) => link.textContent)).toEqual([
        t('contractDetail.missing.buyer'), t('contractDetail.missing.vehicle'), t('contractDetail.missing.price'),
      ])
    })
  }

  it('each link goes to the card that settles it and puts the focus there', async () => {
    const user = userEvent.setup()
    renderContract({ ...READY, contactId: null, contactLabel: null, vehicleSource: null, vehicleLabel: null, grossPrice: null, basePrice: null, vehicleSnapshotFrozenAt: null } as SalesContractRead)
    const missing = await line()
    for (const [label, id] of [['buyer', 'contact'], ['vehicle', 'vehicle'], ['price', 'pricing']] as const) {
      await user.click(within(missing).getByRole('button', { name: t(`contractDetail.missing.${label}`) }))
      expect(scrolled.at(-1)).toBe(part(id))
      expect(part(id).contains(document.activeElement)).toBe(true)
    }
  })

  it('a buyer without an address: the link opens the contact over the contract', async () => {
    const user = userEvent.setup()
    renderContract(READY, contact({ id: 'cust-1', address: null }))
    await user.click(within(await line()).getByRole('button', { name: t('contractDetail.missing.address') }))
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
    expect(screen.getByTestId('contract-missing')).toBeInTheDocument()
  })

  it('a do-not-contact buyer and a legal text that cannot print are named too', async () => {
    const user = userEvent.setup()
    renderContract(READY, contact({ id: 'cust-1', address: ADDRESS, lifecycleStatus: 'do_not_contact' }), [BLOCKED_TERM])
    const missing = await line()
    expect(within(missing).getByRole('button', { name: t('contractDetail.missing.doNotContact') })).toBeInTheDocument()
    await user.click(await within(missing).findByRole('button', { name: t('contractDetail.missing.terms') }))
    expect(scrolled.at(-1)).toBe(part('terms'))
  })

  it('nothing is said on a complete contract, nor on one that is no longer pending', async () => {
    renderContract(READY)
    await waitFor(() => expect(screen.getByRole('button', { name: t('contractDetail.actions.confirm') })).toBeEnabled())
    await new Promise((resolve) => setTimeout(resolve, 50))
    expect(screen.queryByTestId('contract-missing')).toBeNull()
  })

  it('a contract priced without inputs has no vehicle card: the car is named, without a link that leads nowhere', async () => {
    renderContract({ ...READY, vehicleSource: null, vehicleSnapshotFrozenAt: null } as SalesContractRead)
    const missing = await line()
    expect(missing).toHaveTextContent(t('contractDetail.missing.vehicle'))
    expect(within(missing).queryByRole('button', { name: t('contractDetail.missing.vehicle') })).toBeNull()
  })

  it('a cancelled contract without a buyer asks for nothing', async () => {
    renderContract({ ...READY, contactId: null, contactLabel: null, status: 'cancelled' } as SalesContractRead)
    await screen.findByRole('button', { name: t('contractDetail.actions.confirm') })
    expect(screen.queryByTestId('contract-missing')).toBeNull()
  })
})
