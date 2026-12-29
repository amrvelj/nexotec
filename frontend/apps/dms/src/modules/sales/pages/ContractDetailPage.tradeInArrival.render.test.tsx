// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeRequest } from '../../../test/fakeBackend'
import type { SalesContractRead } from '../../../api/types'
import { ContractDetailPage } from './ContractDetailPage'

// KAN-1566 (UIR-37; PRD Sales v2 FR-S-33): the line «Eintausch …» of a signed contract, its click
// «Eintausch ist da» and its «Zurücknehmen».

const WITH_CONTACT = {
  id: 'k1',
  contractNumber: 'V-000001',
  offerNumber: 'O-000001',
  status: 'confirmed',
  version: 4,
  contactId: 'cust-1',
  contactLabel: 'Ursula Vogt',
  vehicleSource: 'stock',
  vehicleLabel: 'Seat Leon',
  grossPrice: '32000.00',
  tradeInVin: 'WVWZZZCDZMW000001',
  tradeInLabel: 'VW Golf 1.5 TSI',
  tradeInValue: '9000.00',
  tradeInReceivedAt: null,
  tradeInReceivedByLabel: null,
  tradeInReceivedSource: null,
  isInvoiceable: true,
  isLegacy: false,
} as unknown as SalesContractRead

const NOTED = {
  ...WITH_CONTACT,
  version: 5,
  tradeInReceivedAt: '2026-12-23T10:15:00Z',
  tradeInReceivedByLabel: 'Maria Verkauf',
  tradeInReceivedSource: 'seller',
} as SalesContractRead

const NOTE = 'Eintausch ist da'
const TAKE_BACK = 'Zurücknehmen'

const session = (writableCapabilities: string[]) => ({
  match: /\/auth\/me$/,
  handler: () => ({
    user: { id: 'user-1', firstName: 'Test', lastName: 'User', email: 'test@example.ch', accessRoles: [] },
    activeDealership: { id: 'd-1', legalName: 'Garage Nord AG' },
    memberships: [{ id: 'd-1', legalName: 'Garage Nord AG' }],
    entitlements: ['sales'],
    writableCapabilities,
  }),
})

function show(
  contract: SalesContractRead,
  onWrite: (req: FakeRequest) => unknown = () => contract,
  capabilities = ALL_GATED_CAPABILITIES,
) {
  let current = contract
  const backend = installFakeBackend([
    session(capabilities),
    { match: /^\/sales\/contracts\/k1$/, handler: () => current },
    { match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [] }) },
    { method: 'POST', match: /^\/sales\/contracts\/k1\/trade-in-received(\/take-back)?$/, handler: onWrite },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/sales/contracts/:id" element={<ContractDetailPage />} />
    </Routes>,
    { route: '/sales/contracts/k1' },
  )
  return { backend, serverNowHas: (next: SalesContractRead) => (current = next) }
}

const line = () => screen.findByTestId('trade-in-arrival')

beforeEach(() => i18n.changeLanguage('de'))
afterEach(cleanup)

describe('ContractDetailPage › the trade-in of a signed contract (KAN-1566)', () => {
  it('says that the car is still with the contact and notes its arrival with one click', async () => {
    const user = userEvent.setup()
    const { backend } = show(WITH_CONTACT, () => NOTED)
    expect(await line()).toHaveTextContent('Eintausch VW Golf 1.5 TSI: noch beim Kontakt.')

    await user.click(within(await line()).getByRole('button', { name: NOTE }))

    await waitFor(async () =>
      expect(await line()).toHaveTextContent('Eintausch ist da seit 23.12.2026 · vermerkt von Maria Verkauf'),
    )
    const [post] = backend.callsTo(/\/trade-in-received$/, 'POST')
    expect(post!.headers.get('If-Match')).toBe('4')
    expect(post!.headers.get('Idempotency-Key')).toBeTruthy()
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(within(await line()).queryByRole('button', { name: NOTE })).toBeNull()
  })

  it('takes a seller’s note back under the version on screen', async () => {
    const user = userEvent.setup()
    const { backend } = show(NOTED, () => ({ ...WITH_CONTACT, version: 6 }))

    await user.click(within(await line()).getByRole('button', { name: TAKE_BACK }))

    await waitFor(async () => expect(await line()).toHaveTextContent('noch beim Kontakt.'))
    expect(backend.callsTo(/\/take-back$/, 'POST')[0]!.headers.get('If-Match')).toBe('5')
  })

  it.each([
    ['invoice_request', 'Eintausch ist da seit 23.12.2026 · mit der Rechnungsanforderung'],
    ['handover', 'Eintausch ist da seit 23.12.2026 · mit der Übergabe'],
  ])('a note that came with «%s» says so and stays', async (source, text) => {
    show({ ...NOTED, tradeInReceivedSource: source } as SalesContractRead)

    expect(await line()).toHaveTextContent(text)
    expect(within(await line()).queryByRole('button')).toBeNull()
  })

  it('a note without a name says the day alone', async () => {
    show({ ...NOTED, tradeInReceivedByLabel: null } as SalesContractRead)

    expect((await line()).textContent).toBe(`Eintausch ist da seit 23.12.2026${TAKE_BACK}`)
  })

  it('shows the line without a button to somebody who may not write contracts', async () => {
    show(WITH_CONTACT, undefined, ALL_GATED_CAPABILITIES.filter((c) => c !== 'sales_contracts'))

    expect(await line()).toHaveTextContent('noch beim Kontakt.')
    expect(within(await line()).queryByRole('button')).toBeNull()
  })

  it.each([
    ['a contract that is not signed', { status: 'pending' }],
    ['a cancelled contract', { status: 'cancelled' }],
    ['a contract from the legacy system', { isLegacy: true }],
    ['a contract without a trade-in', { tradeInVin: null, tradeInLabel: null, tradeInValue: null }],
  ])('says nothing on %s', async (_name, change) => {
    show({ ...WITH_CONTACT, ...change } as SalesContractRead)

    expect((await screen.findAllByText(/V-000001/)).length).toBeGreaterThan(0)
    expect(screen.queryByTestId('trade-in-arrival')).toBeNull()
  })

  it('a refused click says the reason and shows what the contract says now', async () => {
    const user = userEvent.setup()
    const { serverNowHas } = show(WITH_CONTACT, () => {
      serverNowHas(NOTED)
      return status(409, {
        error: {
          code: 'conflict',
          message: 'english',
          details: { reason: 'trade_in_already_received', tradeInReceivedAt: NOTED.tradeInReceivedAt },
        },
      })
    })

    await user.click(within(await line()).getByRole('button', { name: NOTE }))

    expect(await within(await line()).findByRole('alert')).toHaveTextContent(
      'Der Eintausch ist bereits als da vermerkt, seit 23.12.2026.',
    )
    await waitFor(async () => expect(await line()).toHaveTextContent('vermerkt von Maria Verkauf'))
  })

  it.each([
    ['fr', 'Reprise VW Golf 1.5 TSI : encore chez le contact.'],
    ['it', 'Permuta VW Golf 1.5 TSI: ancora presso il contatto.'],
    ['en', 'Trade-in VW Golf 1.5 TSI: still with the contact.'],
  ])('speaks %s', async (language, text) => {
    await i18n.changeLanguage(language)
    show(WITH_CONTACT)

    expect(await line()).toHaveTextContent(text)
  })
})
