// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_GATED_CAPABILITIES, installFakeBackend, readableModulesOf, type FakeRoute } from '../../../test/fakeBackend'
import { contact } from '../../../test/fixtures'
import type { SalesOfferRead } from '../../../api/types'
import { buildDealRowActions } from '../components/dealRowMenu'
import { OfferDetailContent } from './OfferDetailPage'
import { OfferWorkspacePage } from './OfferWorkspacePage'

// KAN-948 (E2E on staging, 2026-12-03):
// 1. A draft's car and buyer can be changed and taken off again while it is
//    editable — «Fahrzeug ändern» / «Fahrzeug entfernen» (`vehicleSource: null`,
//    which clears the car on the server) and «Kontakt ändern» / «Kontakt
//    entfernen» (`contactId: null`); read-only (a live contract) they are disabled.
// 2. The sent offer's «Weitere Aktionen» carries the offer's full row menu (ADR-061).
// 3. No developer text on the seller's screen (the leasing and trade-in hints).
// 4. Internal cost and margin sit behind a disclosure, closed on every load.
// 5. The sent offer shows one filled (primary) button, not two.

const draft = (overrides: Partial<SalesOfferRead> = {}) =>
  ({
    id: 'o1', offerNumber: 'O-000021', status: 'draft', contactId: 'cust-1', contactLabel: 'Hans Müller',
    vehicleSource: 'stock', stockItemId: 'si-4', stockItemLabel: 'S-000004', vehicleLabel: 'Kia Ceed',
    configurationId: null, vehicleSnapshotFrozenAt: '2026-12-03T10:00:00Z',
    basePrice: '24900.00', listPrice: '24900.00', grossPrice: '24900.00', costBasis: '19426.46', margin: '5473.54',
    discountType: null, discountValue: null,
    tradeInVehicleId: null, tradeInConfigurationId: null, tradeInLabel: null, tradeInVin: null,
    tradeInValuationId: null, tradeInValue: null,
    containers: [
      { id: 'contact', requirement: 'required', status: 'complete' },
      { id: 'vehicle', requirement: 'required', status: 'complete' },
      { id: 'pricing', requirement: 'required', status: 'complete' },
    ],
    version: 4, leasingDownPayment: null, leasingTermMonths: null, leasingKmPerYear: null,
    liveContractId: null, liveContractNumber: null, ownerUserId: 'user-1', ownerLabel: 'Test User',
    ...overrides,
  }) as unknown as SalesOfferRead

const session: FakeRoute = {
  method: 'GET',
  match: /\/auth\/me$/,
  handler: () => ({
    user: { id: 'user-1', firstName: 'Test', lastName: 'User', email: 'test@example.ch', accessRoles: [] },
    activeDealership: { id: 'd-1', legalName: 'Garage Nord AG' },
    memberships: [{ id: 'd-1', legalName: 'Garage Nord AG' }],
    entitlements: ['sales'],
    readableModules: readableModulesOf(['sales']),
    writableCapabilities: ALL_GATED_CAPABILITIES,
  }),
}

function installWorkspace(initial: SalesOfferRead) {
  let current = initial
  return installFakeBackend([
    session,
    { method: 'GET', match: /^\/contacts\/cust-1$/, handler: () => contact({ id: 'cust-1', firstName: 'Hans', lastName: 'Müller' }) },
    { method: 'GET', match: /^\/contacts$/, handler: () => ({ items: [contact({ id: 'cust-2', contactNumber: 'K-000002', firstName: 'Anna', lastName: 'Keller' })], nextCursor: null }) },
    { method: 'GET', match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [{ id: 'user-1', label: 'Test User' }] }) },
    { method: 'GET', match: /^\/sales\/offers\/o1$/, handler: () => current },
    { method: 'GET', match: /^\/sales\/offers\/o1\/line-items$/, handler: () => ({ items: [] }) },
    { method: 'GET', match: /^\/integrations\/capabilities\//, handler: () => ({ capabilityCode: 'x', granted: false }) },
    {
      method: 'GET',
      match: /^\/inventory\/stock-items$/,
      handler: () => ({ items: [{ id: 'si-9', stockNumber: 'S-000009', vehicleLabel: 'Škoda Octavia', vin: null }], nextCursor: null }),
    },
    {
      method: 'PATCH',
      match: /^\/sales\/offers\/o1$/,
      handler: (req) => {
        const body = req.body as Record<string, unknown>
        const next: Record<string, unknown> = { ...current, version: current.version + 1 }
        if ('vehicleSource' in body && body.vehicleSource === null) {
          Object.assign(next, { vehicleSource: null, stockItemId: null, stockItemLabel: null, vehicleLabel: null, vehicleSnapshotFrozenAt: null, grossPrice: null, margin: null, costBasis: null })
        } else if (body.stockItemId) {
          Object.assign(next, { vehicleSource: 'stock', stockItemId: body.stockItemId, stockItemLabel: 'S-000009', vehicleLabel: body.vehicleLabel })
        }
        if ('contactId' in body) {
          Object.assign(next, { contactId: body.contactId, contactLabel: body.contactId ? 'Anna Keller' : null })
        }
        current = next as unknown as SalesOfferRead
        return current
      },
    },
  ])
}

function renderWorkspace() {
  return renderWithProviders(
    <Routes>
      <Route path="/sales/offers/:id" element={<OfferWorkspacePage />} />
    </Routes>,
    { route: '/sales/offers/o1' },
  )
}

const k = (key: string) => i18n.t(key)

// KAN-1260: the tile row above the cards names the chosen car too; these tests are about the card.
const vehicleCard = () => within(document.querySelector<HTMLElement>('[data-offer-part="vehicle"]')!)

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('a draft changes and removes its car (KAN-948)', () => {
  it('«Fahrzeug entfernen» takes the car off with `vehicleSource: null` under If-Match', async () => {
    const user = userEvent.setup()
    const backend = installWorkspace(draft())
    renderWorkspace()

    await user.click(await screen.findByRole('button', { name: k('offerWorkspace.vehicle.remove') }))

    await waitFor(() => expect(backend.callsTo(/^\/sales\/offers\/o1$/, 'PATCH')).toHaveLength(1))
    const [call] = backend.callsTo(/^\/sales\/offers\/o1$/, 'PATCH')
    expect(call.body).toEqual({ vehicleSource: null })
    expect(call.headers.get('If-Match')).toBe('4')
    // Back to the empty container: the two ways in.
    expect(await screen.findByRole('button', { name: k('offerWorkspace.vehicle.search') })).toBeEnabled()
    expect(screen.queryByText('Kia Ceed')).toBeNull()
  })

  it('«Fahrzeug ändern» offers the stock search, and the car picked replaces the old one', async () => {
    const user = userEvent.setup()
    const backend = installWorkspace(draft())
    renderWorkspace()

    await user.click(await screen.findByRole('button', { name: k('offerWorkspace.vehicle.change') }))
    await user.click(screen.getByRole('button', { name: k('offerWorkspace.vehicle.search') }))
    await user.type(screen.getByPlaceholderText(k('offerWorkspace.vehicle.searchPlaceholder')), 'Octavia')
    await user.click(await screen.findByText('Škoda Octavia'))

    await waitFor(() => expect(backend.callsTo(/^\/sales\/offers\/o1$/, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(/^\/sales\/offers\/o1$/, 'PATCH')[0].body).toEqual({
      vehicleSource: 'stock',
      stockItemId: 'si-9',
      vehicleLabel: 'Škoda Octavia',
    })
    expect(await vehicleCard().findByText('Škoda Octavia')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: k('offerWorkspace.vehicle.change') })).toBeEnabled()
  })

  it('«Fahrzeug ändern» can be abandoned: the car stays, nothing is sent', async () => {
    const user = userEvent.setup()
    const backend = installWorkspace(draft())
    renderWorkspace()

    await user.click(await screen.findByRole('button', { name: k('offerWorkspace.vehicle.change') }))
    await user.click(screen.getByRole('button', { name: k('common.cancel') }))

    expect(vehicleCard().getByText('Kia Ceed')).toBeInTheDocument()
    expect(backend.callsTo(/^\/sales\/offers\/o1$/, 'PATCH')).toHaveLength(0)
  })
})

describe('a draft changes and removes its buyer (KAN-948)', () => {
  it('«Kontakt entfernen» clears the buyer; «Kontakt ändern» picks another', async () => {
    const user = userEvent.setup()
    const backend = installWorkspace(draft())
    renderWorkspace()

    await user.click(await screen.findByRole('button', { name: k('offerWorkspace.contact.change') }))
    const dialog = await screen.findByRole('dialog', { name: k('offerWorkspace.contact.search') })
    await user.type(within(dialog).getByPlaceholderText(k('offerWorkspace.contact.search')), 'Keller')
    await user.click(await within(dialog).findByText('Anna Keller'))
    await waitFor(() => expect(backend.callsTo(/^\/sales\/offers\/o1$/, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(/^\/sales\/offers\/o1$/, 'PATCH')[0].body).toEqual({ contactId: 'cust-2' })

    await user.click(await screen.findByRole('button', { name: k('offerWorkspace.contact.remove') }))
    await waitFor(() => expect(backend.callsTo(/^\/sales\/offers\/o1$/, 'PATCH')).toHaveLength(2))
    expect(backend.callsTo(/^\/sales\/offers\/o1$/, 'PATCH')[1].body).toEqual({ contactId: null })
    expect(await screen.findByRole('button', { name: k('offerWorkspace.contact.search') })).toBeEnabled()
  })

  it('read-only (a live contract), the four are disabled; the name and the stock number still open', async () => {
    installWorkspace(draft({ liveContractId: 'k7', liveContractNumber: 'V-000007' } as Partial<SalesOfferRead>))
    renderWorkspace()

    for (const key of ['vehicle.change', 'vehicle.remove', 'contact.change', 'contact.remove']) {
      expect(await screen.findByRole('button', { name: k(`offerWorkspace.${key}`) })).toBeDisabled()
    }
    expect(screen.getByRole('button', { name: 'Hans Müller' })).toBeEnabled()
  })
})

describe('no developer text, internal cost closed (KAN-948)', () => {
  it('shows neither the leasing note nor a trade-in promise, in any language', async () => {
    installWorkspace(draft())
    renderWorkspace()

    await screen.findByText(k('offerContainers.leasing'))
    expect(document.body.textContent).not.toMatch(/S-D03|nächster Schritt|Leasingrechner/)
    for (const key of ['offerWorkspace.leasing.hint', 'offerWorkspace.tradeIn.readyHint', 'offerWorkspace.tradeIn.emptyHint', 'offerWorkspace.pricing.readyHint']) {
      for (const lng of ['de', 'fr', 'it', 'en']) {
        await i18n.loadLanguages(lng)
        expect(i18n.exists(key, { lng }), `${key} (${lng})`).toBe(false)
      }
    }
  })

  it('Einstandspreis and Marge are behind a closed disclosure on every load, openable read-only too', async () => {
    const user = userEvent.setup()
    installWorkspace(draft({ liveContractId: 'k7', liveContractNumber: 'V-000007' } as Partial<SalesOfferRead>))
    renderWorkspace()

    const toggle = await screen.findByRole('button', { name: k('offerWorkspace.pricing.internalOnly') })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByText(k('offerWorkspace.pricing.costBasis'))).toBeNull()
    expect(screen.queryByText(k('offerWorkspace.pricing.margin'))).toBeNull()

    await user.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText(k('offerWorkspace.pricing.costBasis'))).toBeInTheDocument()
    expect(screen.getByText(k('offerWorkspace.pricing.margin'))).toBeInTheDocument()
  })
})

describe('the sent offer (KAN-948)', () => {
  const OPEN = draft({ status: 'open', ownerUserId: 'user-1' })

  function renderOpen() {
    installFakeBackend([
      session,
      { method: 'GET', match: /^\/sales\/offers\/o1$/, handler: () => OPEN },
      { match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/sales\/offers\/o1\/versions$/, handler: () => ({ items: [] }) },
      { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [{ id: 'user-1', label: 'Test User' }] }) },
    ])
    renderWithProviders(
      <Routes>
        <Route path="/sales/offers/:id" element={<OfferDetailContent offerId="o1" />} />
      </Routes>,
      { route: '/sales/offers/o1' },
    )
  }

  it('has one primary button: «Dokument erzeugen» is no second filled button', async () => {
    renderOpen()

    const primary = await screen.findByRole('button', { name: k('offerDetail.actions.createContract') })
    const generate = await screen.findByRole('button', { name: k('salesDocuments.generate') })
    // A Mantine Button without a variant is filled (Mantine's default), and then carries no data-variant.
    const isFilled = (b: HTMLElement) =>
      b.classList.contains('mantine-Button-root') && (b.getAttribute('data-variant') ?? 'filled') === 'filled'
    expect(isFilled(generate)).toBe(false)
    expect(screen.getAllByRole('button').filter(isFilled)).toEqual([primary])
  })

  it('«Weitere Aktionen» carries the offer row menu: same items, same order', async () => {
    const user = userEvent.setup()
    renderOpen()

    await user.click(await screen.findByRole('button', { name: k('common.moreActions') }))
    const items = (await screen.findAllByRole('menuitem')).map((item) => item.textContent ?? '')
    const t = i18n.t.bind(i18n) as unknown as (key: string, options?: Record<string, unknown>) => string
    const row = buildDealRowActions(t, { entityType: 'offer', ...OPEN, offerId: 'o1', contractId: null }, {
      currentUserId: 'user-1', onOpen: () => {}, onTakeOver: () => {}, canCreateContract: true, creatingContract: false,
      onCreateContract: () => {}, canWriteOffers: true, onCancelOffer: () => {},
    })
    const expected = [...(row.edit ?? []), ...(row.createFrom ?? []), ...(row.destructive ?? [])].map((a) => a.label)
    expect(expected.length).toBeGreaterThan(1)
    expect(items.map((text) => expected.find((label) => text.startsWith(label)))).toEqual(expected)
  })
})
