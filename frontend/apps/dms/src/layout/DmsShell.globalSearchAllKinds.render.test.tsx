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
// KAN-1332 — an offer by its number (a draft, and the contract made from it),
// workshop orders and articles for a Betrieb with Aftersales.
// KAN-1641 — a cancelled contract by its number, though its deal's row is the offer's again.
// KAN-872 — every kind but contacts and vehicles follows what the role may read.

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
/** KAN-1641: as its own list hands it out; its deal's row is the offer's again. */
const CANCELLED = {
  id: 'contract-7', contractNumber: 'V-000007', offerId: 'offer-7', offerNumber: 'O-000031', status: 'cancelled',
  contactLabel: 'Beat Keller', vehicleLabel: 'Seat Leon',
}
const VALUATION = {
  id: 'val-1', valuationNumber: 'B-000009', vehicleMake: 'Kia', vehicleModel: 'Niro', vehicleVin: null, contactLabel: 'Hans Kia',
}

const ORDER = {
  id: 'order-1', orderNumber: 'SA-2026-00002', contact: { contactId: 'cust-1', label: 'Hans Kia' }, vehicleLabel: 'Kia Ceed',
}
const ARTICLE = { id: 'art-1', number: '100', name: 'Ölfilter Kia', manufacturer: 'Mann', manufacturerNumber: 'W 712/94' }

type Answers = {
  stock?: unknown; deals?: unknown; contractOfThatNumber?: unknown; valuations?: unknown; vehicles?: unknown
  orders?: unknown; articles?: unknown; articleOfThatNumber?: unknown
}

function Where() {
  return <div>at {useLocation().pathname}</div>
}

function renderShell(
  answers: Answers,
  entitlements: readonly string[] = ALL_ENTITLEMENTS,
  readableModules: { module: string; withPrices: boolean; unreadableCapabilities?: string[] }[] = readableModulesOf(entitlements),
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
    { method: 'GET', match: /\/sales\/contracts$/, handler: () => answers.contractOfThatNumber ?? page([]) },
    { method: 'GET', match: /\/valuations$/, handler: () => answers.valuations ?? page([]) },
    { method: 'GET', match: /\/service-orders$/, handler: () => answers.orders ?? page([]) },
    {
      method: 'GET',
      match: /\/dealerships\/d-1\/parts\/articles$/,
      handler: ({ params }) =>
        (params.has('filter') ? answers.articleOfThatNumber : answers.articles) ?? page([]),
    },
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
  it('groups contacts, stock cars, offers and contracts, valuations, workshop orders and parts, in that order', async () => {
    renderShell({
      stock: page([STOCK]), deals: page([OFFER, CONTRACT]), valuations: page([VALUATION]), orders: page([ORDER]),
      articles: page([ARTICLE]),
    })
    await search('Kia')

    expect(await screen.findAllByRole('option')).toHaveLength(7)
    const list = within(screen.getByRole('dialog'))
    const headings = [
      tr('shell.nav.contacts'), tr('shell.nav.inventory'), tr('shell.nav.sales'), tr('shell.nav.valuations'),
      tr('shell.globalSearch.serviceOrders'), tr('shell.nav.parts'),
    ].map((label) => list.getByText(label))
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

  it('Werkstatt closed to the role: neither its orders nor the articles are asked for (KAN-872)', async () => {
    const readable = readableModulesOf(ALL_ENTITLEMENTS).filter(({ module }) => module !== 'workshop')
    const backend = renderShell({ orders: page([ORDER]), articles: page([ARTICLE]), stock: page([STOCK]) }, ALL_ENTITLEMENTS, readable)
    await search('Kia')

    await screen.findByRole('option', { name: new RegExp(STOCK.stockNumber) })
    expect(backend.callsTo(/\/(service-orders|parts\/articles)$/)).toHaveLength(0)
  })

  it('a role that reads only part of Werkstatt is asked for that part alone (KAN-872)', async () => {
    const readable = readableModulesOf(ALL_ENTITLEMENTS).map((entry) =>
      entry.module === 'workshop' ? { ...entry, unreadableCapabilities: ['service_orders'] } : entry,
    )
    const backend = renderShell({ orders: page([ORDER]), articles: page([ARTICLE]) }, ALL_ENTITLEMENTS, readable)
    await search('Ölfilter')

    await screen.findByRole('option', { name: /Ölfilter Kia/ })
    expect(backend.callsTo(/\/service-orders$/)).toHaveLength(0)
  })

  it('KAN-1332: a draft offer is asked for by its number and says it is a draft', async () => {
    const draft = { ...OFFER, number: 'O-000029', offerNumber: 'O-000029', status: 'draft' }
    const backend = renderShell({ deals: page([draft]) })
    await search(' O-000029 ')

    const option = await screen.findByRole('option', { name: /O-000029/ })
    expect(
      within(option).getByText(`${tr('salesEnums.entityType.offer')} · ${tr('salesEnums.dealStatus.draft')} · ${OFFER.vehicleLabel}`),
    ).toBeInTheDocument()
    const asked = backend.callsTo(/\/sales\/deals$/).at(-1)?.params
    expect(asked?.get('q')).toBe('O-000029')
    expect(asked?.get('draftByNumber')).toBe('true')
    await userEvent.click(option)
    expect(await screen.findByText(`at /sales/offers/${OFFER.offerId}`)).toBeInTheDocument()
  })

  it('KAN-1332: a contract found by the number of the offer it came from names that offer', async () => {
    renderShell({ deals: page([{ ...CONTRACT, offerNumber: 'O-000029', status: 'confirmed' }]) })
    await search('o-000029')

    const option = await screen.findByRole('option', { name: new RegExp(CONTRACT.number) })
    expect(
      within(option).getByText(
        `${tr('salesEnums.entityType.contract')} · ${tr('salesEnums.entityType.offer')} O-000029 · ${CONTRACT.vehicleLabel}`,
      ),
    ).toBeInTheDocument()
    await userEvent.click(option)
    expect(await screen.findByText(`at /sales/contracts/${CONTRACT.contractId}`)).toBeInTheDocument()
  })

  it('KAN-1641: a cancelled contract whose row went back to its offer is found by its number, says so and opens', async () => {
    const backend = renderShell({ contractOfThatNumber: page([CANCELLED]) })
    await search(' V-000007 ')

    const option = await screen.findByRole('option', { name: /V-000007/ })
    expect(within(option).getByText(CANCELLED.contactLabel)).toBeInTheDocument()
    expect(
      within(option).getByText(
        `${tr('salesEnums.entityType.contract')} · ${tr('salesEnums.dealStatus.cancelled')} · ${CANCELLED.vehicleLabel}`,
      ),
    ).toBeInTheDocument()
    expect(backend.callsTo(/\/sales\/contracts$/).at(-1)?.params.get('number')).toBe('V-000007')
    await userEvent.click(option)
    expect(await screen.findByText(`at /sales/contracts/${CANCELLED.id}`)).toBeInTheDocument()
  })

  it('KAN-1641: a cancelled contract with a row of its own stands once, and says that it is cancelled', async () => {
    const row = { ...CONTRACT, number: CANCELLED.contractNumber, contractId: CANCELLED.id, status: 'cancelled' }
    renderShell({ deals: page([row]), contractOfThatNumber: page([CANCELLED]) })
    await search(CANCELLED.contractNumber)

    const [option, ...others] = await screen.findAllByRole('option', { name: /V-000007/ })
    expect(others).toEqual([])
    expect(option).toHaveTextContent(tr('salesEnums.dealStatus.cancelled'))
  })

  it('KAN-1641: the contract whose number was typed stands before the deals that only hold it', async () => {
    const others = [1, 2, 3, 4, 5].map((n) => ({
      ...CONTRACT, id: `deal-${n}`, contractId: `contract-1${n}`, number: `V-000007${n}`, status: 'confirmed',
    }))
    renderShell({ deals: page(others), contractOfThatNumber: page([CANCELLED]) })
    await search(CANCELLED.contractNumber)

    const options = await screen.findAllByRole('option', { name: /V-000007/ })
    expect(options).toHaveLength(5)
    expect(options[0]).toHaveTextContent(CANCELLED.contactLabel)
  })

  it('KAN-1641: a name without a figure asks for no contract number', async () => {
    const backend = renderShell({ stock: page([STOCK]) })
    await search('Kia')
    await screen.findByRole('option', { name: new RegExp(STOCK.stockNumber) })
    expect(backend.callsTo(/\/sales\/contracts$/)).toHaveLength(0)
  })

  it('KAN-1641: Verkauf closed to the role: no contract is asked for by its number', async () => {
    const readable = readableModulesOf(ALL_ENTITLEMENTS).filter(({ module }) => module !== 'sales')
    const backend = renderShell({ contractOfThatNumber: page([CANCELLED]) }, ALL_ENTITLEMENTS, readable)
    await search(CANCELLED.contractNumber)

    await screen.findByRole('option', { name: new RegExp(CONTACT.contactNumber) })
    expect(backend.callsTo(/\/sales\/(deals|contracts)$/)).toHaveLength(0)
  })

  // KAN-1788 (Anto, 2026-12-27, 2 A).
  it('KAN-1788: a cancelled offer says that it is cancelled, as a contract does; an open one does not', async () => {
    const cancelled = { ...OFFER, id: 'deal-8', number: 'O-000032', offerId: 'offer-8', offerNumber: 'O-000032', status: 'cancelled' }
    renderShell({ deals: page([cancelled, { ...OFFER, status: 'open' }]) })
    await search('Kia')

    const option = await screen.findByRole('option', { name: /O-000032/ })
    expect(
      within(option).getByText(
        `${tr('salesEnums.entityType.offer')} · ${tr('salesEnums.dealStatus.cancelled')} · ${OFFER.vehicleLabel}`,
      ),
    ).toBeInTheDocument()
    expect(screen.getByRole('option', { name: /O-2026-0007/ })).not.toHaveTextContent(tr('salesEnums.dealStatus.cancelled'))
  })

  it('KAN-1788: an offer listed only for its cancelled contract does not stand beside that contract', async () => {
    const offer = {
      ...OFFER, id: 'offer-7', offerId: 'offer-7', number: 'O-000031', offerNumber: 'O-000031', status: 'open',
      cancelledContractNumber: CANCELLED.contractNumber,
    }
    renderShell({ deals: page([offer]), contractOfThatNumber: page([CANCELLED]) })
    await search(CANCELLED.contractNumber)

    expect(await screen.findByRole('option', { name: /V-000007/ })).toBeInTheDocument()
    expect(screen.queryByRole('option', { name: /O-000031/ })).toBeNull()
  })

  it('KAN-1332: a workshop order shows its number, contact and car, and opens the order', async () => {
    renderShell({ orders: page([ORDER]) })
    await search(ORDER.orderNumber)

    const option = await screen.findByRole('option', { name: new RegExp(ORDER.orderNumber) })
    expect(within(option).getByText(ORDER.contact.label)).toBeInTheDocument()
    expect(within(option).getByText(ORDER.vehicleLabel)).toBeInTheDocument()
    await userEvent.click(option)
    expect(await screen.findByText(`at /aftersales/orders/${ORDER.id}`)).toBeInTheDocument()
  })

  it('KAN-1332: an article shows its number, name and manufacturer, and opens the article', async () => {
    renderShell({ articles: page([ARTICLE]) })
    await search('Ölfilter')

    const option = await screen.findByRole('option', { name: /Ölfilter Kia/ })
    expect(within(option).getByText(ARTICLE.number)).toBeInTheDocument()
    expect(within(option).getByText('Mann · W 712/94')).toBeInTheDocument()
    await userEvent.click(option)
    expect(await screen.findByText(`at /parts/articles/${ARTICLE.id}`)).toBeInTheDocument()
  })

  it('KAN-1332: the article whose number was typed stands first, once, however many others hold it', async () => {
    const others = ['0100', 'A-100', 'B-100', 'C-100', 'D-100'].map((number, i) => ({ ...ARTICLE, id: `other-${i}`, number }))
    const backend = renderShell({ articles: page(others), articleOfThatNumber: page([ARTICLE]) })
    await search('100')

    await screen.findByRole('option', { name: /0100/ })
    const numbers = screen.getAllByRole('option').map((o) => o.textContent ?? '').filter((text) => text.includes(ARTICLE.name))
    expect(numbers).toHaveLength(5)
    expect(numbers[0]).toMatch(/^100/)
    const asked = backend.callsTo(/\/parts\/articles$/).map((c) => c.params.get('filter'))
    expect(asked).toContain('number:equals:100')
  })

  it('KAN-1332: a dash alone asks for no article, and spaces alone for nothing', async () => {
    const backend = renderShell({ articles: page([ARTICLE]) })
    await search('-')
    await screen.findByRole('option', { name: new RegExp(CONTACT.contactNumber) })
    expect(backend.callsTo(/\/parts\/articles$/)).toHaveLength(0)

    const asked = backend.callsTo(/\/contacts$/).length
    await userEvent.clear(screen.getByRole('combobox'))
    await userEvent.type(screen.getByRole('combobox'), '  ')
    expect(await screen.findByText(tr('shell.globalSearch.noResults'))).toBeInTheDocument()
    expect(backend.callsTo(/\/contacts$/)).toHaveLength(asked)
  })

  it('KAN-1332: a Betrieb without Aftersales is not asked for workshop orders or articles', async () => {
    const backend = renderShell({ orders: page([ORDER]), articles: page([ARTICLE]) }, ALL_ENTITLEMENTS.filter((e) => e !== 'aftersales'))
    await search('Kia')

    await screen.findByRole('option', { name: new RegExp(CONTACT.contactNumber) })
    expect(backend.callsTo(/\/(service-orders|parts\/articles)$/)).toHaveLength(0)
  })

  it('KAN-1332: workshop orders or articles closed since the session was read (403) keep the other groups', async () => {
    const refused = status(403, { code: 'forbidden' })
    renderShell({ orders: page([ORDER]), articles: refused, articleOfThatNumber: refused })
    await search('Kia')

    await screen.findByRole('option', { name: new RegExp(ORDER.orderNumber) })
    expect(within(screen.getByRole('dialog')).queryByText(tr('shell.nav.parts'))).not.toBeInTheDocument()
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
