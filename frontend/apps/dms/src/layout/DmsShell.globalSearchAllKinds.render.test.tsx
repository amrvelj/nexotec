// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes, useLocation } from 'react-router-dom'
import i18n from '../i18n'
import { renderWithProviders } from '../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend, readableModulesOf, status, type FakeBackend } from '../test/fakeBackend'
import { DmsShell } from './DmsShell'

// KAN-922 — ⌘K covers everything (Anto, 2026-12-02: «it should cover all»):
// contacts, vehicles, stock cars, offers and contracts, valuations, grouped
// by kind, each opening its record. Each kind is its own context's list read;
// a role that may not read one, or a Betrieb without `sales`, simply has no
// group for it.

const tr = (key: string) => i18n.getFixedT('en')(key)

const EMPTY_PAGE = { items: [], nextCursor: null, total: 0, totalIsEstimate: false }
const page = (items: unknown[]) => ({ items, nextCursor: null, total: items.length, totalIsEstimate: false })

const CONTACT = { id: 'cust-1', contactNumber: 'K-000123', contactType: 'person', firstName: 'Hans', lastName: 'Kia', address: null }
const STOCK = { id: 'stock-1', stockNumber: 'S-000004', vehicleLabel: 'Kia Ceed 1.5 T-GDi', vin: 'KNAFX411BH5123456' }
const OFFER = {
  id: 'deal-1', entityType: 'offer', number: 'O-2026-0007', offerId: 'offer-1', contractId: null,
  contactLabel: 'Hans Kia', vehicleLabel: 'Kia Ceed',
}
const CONTRACT = {
  id: 'deal-2', entityType: 'contract', number: 'V-000003', offerId: 'offer-2', contractId: 'contract-2',
  contactLabel: 'Anna Meier', vehicleLabel: 'Kia Sportage',
}
const VALUATION = {
  id: 'val-1', valuationNumber: 'B-000009', vehicleMake: 'Kia', vehicleModel: 'Niro', vehicleVin: null, contactLabel: 'Hans Kia',
}

type Answers = { stock?: unknown; deals?: unknown; valuations?: unknown; vehicles?: unknown }

function Where() {
  return <div>at {useLocation().pathname}</div>
}

function renderShell(
  answers: Answers,
  entitlements: readonly string[] = ALL_ENTITLEMENTS,
  readableModules: { module: string; withPrices: boolean }[] = readableModulesOf(entitlements),
): FakeBackend {
  const backend = installFakeBackend([
    {
      method: 'GET',
      match: /\/me\/preferences\/ui$/,
      handler: () => ({ payload: { schemaVersion: 1, sidebarCollapsed: false, uiLanguage: 'en', density: 'default' } }),
    },
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: {
          id: 'user-1', dealershipId: 'd-1', firstName: 'Test', lastName: 'Advisor', email: 'advisor@example.ch',
          phone: null, role: 'sales', accessRoles: ['sales'], isDealerManager: false, employmentStatus: 'active',
          authIdentityId: 'auth-1', status: 'active', version: 1,
          createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
        },
        activeDealership: { id: 'd-1', legalName: 'Garage Nord AG' },
        memberships: [{ id: 'd-1', legalName: 'Garage Nord AG' }], entitlements, readableModules,
      }),
    },
    { method: 'GET', match: /\/contacts$/, handler: () => ({ items: [CONTACT], nextCursor: null }) },
    {
      method: 'GET',
      match: /\/vehicle-mdm\/search$/,
      handler: () => ({ resolved: null, pickerCandidates: [], filtered: answers.vehicles ?? EMPTY_PAGE }),
    },
    { method: 'GET', match: /\/inventory\/stock-items$/, handler: () => answers.stock ?? page([]) },
    { method: 'GET', match: /\/sales\/deals$/, handler: () => answers.deals ?? page([]) },
    { method: 'GET', match: /\/valuations$/, handler: () => answers.valuations ?? page([]) },
  ])
  renderWithProviders(
    <DmsShell>
      <Routes>
        <Route path="*" element={<Where />} />
      </Routes>
    </DmsShell>,
  )
  return backend
}

async function search(query: string) {
  await userEvent.click(await screen.findByRole('button', { name: tr('shell.globalSearch.placeholder') }))
  await userEvent.type(screen.getByRole('combobox'), query)
}

afterEach(async () => {
  window.localStorage.clear()
  await i18n.changeLanguage('de')
})

describe('DmsShell global search covers every kind (KAN-922)', () => {
  it('groups contacts, stock cars, offers and contracts, and valuations, in that order', async () => {
    renderShell({ stock: page([STOCK]), deals: page([OFFER, CONTRACT]), valuations: page([VALUATION]) })
    await search('Kia')

    expect(await screen.findAllByRole('option')).toHaveLength(5)
    const headings = [tr('shell.nav.contacts'), tr('shell.nav.inventory'), tr('shell.nav.sales'), tr('shell.nav.valuations')].map(
      (label) => screen.getByText(label),
    )
    for (let i = 1; i < headings.length; i += 1) {
      expect(headings[i - 1].compareDocumentPosition(headings[i]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    }
  })

  it('a stock car shows its stock number, name and VIN, and opens the stock car', async () => {
    renderShell({ stock: page([STOCK]) })
    await search('683.535.588')

    const option = await screen.findByRole('option', { name: new RegExp(STOCK.stockNumber) })
    expect(within(option).getByText(STOCK.vehicleLabel)).toBeInTheDocument()
    expect(within(option).getByText(STOCK.vin)).toBeInTheDocument()
    await userEvent.click(option)
    expect(await screen.findByText(`at /stock/${STOCK.id}`)).toBeInTheDocument()
  })

  it('KAN-1270: a stock car shows its plate beside its VIN (ADR-361)', async () => {
    renderShell({ stock: page([{ ...STOCK, plate: 'ZH 445566' }]) })
    await search('Kia')

    const option = await screen.findByRole('option', { name: new RegExp(STOCK.stockNumber) })
    expect(within(option).getByText(`ZH 445566 · ${STOCK.vin}`)).toBeInTheDocument()
  })

  it('KAN-1270: an ordinary vehicle result shows its current plate; a car without one shows none', async () => {
    const golf = { id: 'veh-1', vin: 'WVWZZZ1KZAW000001', vehicleNumber: 'F-000001', plate: 'AG 525440' }
    const polo = { id: 'veh-2', vin: 'WVWZZZ6RZAW000002', vehicleNumber: 'F-000002', plate: null }
    renderShell({ vehicles: page([golf, polo]) })
    await search('WVWZZZ')

    const withPlate = await screen.findByRole('option', { name: new RegExp(golf.vin) })
    expect(within(withPlate).getByText('AG 525440')).toBeInTheDocument()
    expect(screen.getByRole('option', { name: new RegExp(polo.vin) })).not.toHaveTextContent('AG 525440')
  })

  it('the stock search is asked with what was typed, Stammnummer included', async () => {
    const backend = renderShell({ stock: page([STOCK]) })
    await search('683.535.588')

    await screen.findByRole('option', { name: new RegExp(STOCK.stockNumber) })
    expect(backend.callsTo(/\/inventory\/stock-items$/).at(-1)?.params.get('q')).toBe('683.535.588')
  })

  it('an offer opens the offer and a contract the contract, each named as such', async () => {
    renderShell({ deals: page([OFFER, CONTRACT]) })
    await search('Kia')

    const offer = await screen.findByRole('option', { name: new RegExp(OFFER.number) })
    expect(within(offer).getByText(OFFER.contactLabel)).toBeInTheDocument()
    expect(within(offer).getByText(`${tr('salesEnums.entityType.offer')} · ${OFFER.vehicleLabel}`)).toBeInTheDocument()
    const contract = screen.getByRole('option', { name: new RegExp(CONTRACT.number) })
    expect(within(contract).getByText(`${tr('salesEnums.entityType.contract')} · ${CONTRACT.vehicleLabel}`)).toBeInTheDocument()

    await userEvent.click(contract)
    expect(await screen.findByText(`at /sales/contracts/${CONTRACT.contractId}`)).toBeInTheDocument()
  })

  it('a valuation shows its number, car and contact, and opens the valuation', async () => {
    renderShell({ valuations: page([VALUATION]) })
    await search('Niro')

    const option = await screen.findByRole('option', { name: new RegExp(VALUATION.valuationNumber) })
    expect(within(option).getByText('Kia Niro')).toBeInTheDocument()
    expect(within(option).getByText(VALUATION.contactLabel)).toBeInTheDocument()
    await userEvent.click(option)
    expect(await screen.findByText(`at /valuations/${VALUATION.id}`)).toBeInTheDocument()
  })

  it('a module closed to the role is not asked, each on its own (KAN-872)', async () => {
    const readable = readableModulesOf(ALL_ENTITLEMENTS).filter(({ module }) => module !== 'stock' && module !== 'sales')
    const backend = renderShell({ stock: page([STOCK]), deals: page([OFFER]), valuations: page([VALUATION]) }, ALL_ENTITLEMENTS, readable)
    await search('Kia')

    await screen.findByRole('option', { name: new RegExp(VALUATION.valuationNumber) })
    expect(backend.callsTo(/\/(inventory\/stock-items|sales\/deals)$/)).toHaveLength(0)
    expect(screen.queryByText(tr('shell.globalSearch.error'))).not.toBeInTheDocument()
  })

  it('a kind closed since the session was read (403) has no group; the others still answer', async () => {
    renderShell({ stock: status(403, { code: 'forbidden' }), deals: status(403, { code: 'forbidden' }), valuations: page([VALUATION]) })
    await search('Kia')

    await screen.findByRole('option', { name: new RegExp(VALUATION.valuationNumber) })
    expect(screen.queryByText(tr('shell.nav.inventory'))).not.toBeInTheDocument()
    expect(screen.queryByText(tr('shell.nav.sales'))).not.toBeInTheDocument()
    expect(screen.queryByText(tr('shell.globalSearch.error'))).not.toBeInTheDocument()
  })

  it('a Betrieb without Sales is not asked for stock, offers or valuations', async () => {
    const backend = renderShell({ stock: page([STOCK]) }, ALL_ENTITLEMENTS.filter((e) => e !== 'sales'))
    await search('Kia')

    await screen.findByRole('option', { name: new RegExp(CONTACT.contactNumber) })
    expect(backend.callsTo(/\/(inventory\/stock-items|sales\/deals|valuations)$/)).toHaveLength(0)
  })

  it('a failing source that is no refusal is a failed search, never a silent gap', async () => {
    renderShell({ deals: status(500, { code: 'internal_error' }) })
    await search('Kia')

    expect(await screen.findByText(tr('shell.globalSearch.error'))).toBeInTheDocument()
  })
})
