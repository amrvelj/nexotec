// @vitest-environment jsdom
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest'
import { Route, Routes, useParams } from 'react-router-dom'
import { screen, waitFor } from '@testing-library/react'
import type { FilterPredicate } from '@nexotec/ui-kit'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { SavedViewUrlProbe, expectViewInUrl, seedSavedView } from '../../../test/savedViewUrl'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeBackend } from '../../../test/fakeBackend'
import { ServiceOrdersListPage } from './ServiceOrdersListPage'
import { summary } from '../test/serviceOrderFixtures'
import type { ServiceOrderSummary } from '../../../api/types'
import gridSchemas from '../../../api/gridSchemas.json'
import deOrders from '../../../i18n/locales/de/serviceOrders.json'
import enOrders from '../../../i18n/locales/en/serviceOrders.json'
import frOrders from '../../../i18n/locales/fr/serviceOrders.json'
import itOrders from '../../../i18n/locales/it/serviceOrders.json'

// KAN-810 criterion 6 (D1): the workshop orders — a search and a state filter, both sent to
// the server (Anto, 2026-11-26: no chips yet), every row opening its order.

// jsdom has no layout: the virtualizer renders every row (as in the other list tests).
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

/** The list's own reads — not a tab's one-row count (KAN-1207), which carries its chip too. */
const listCalls = (backend: FakeBackend) => backend.callsTo(/^\/service-orders$/, 'GET').filter((c) => c.params.get('limit') !== '1')
const escape = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
/** A tab of the toolbar line, named with its count. */
const tab = (key: string) => screen.getByRole('button', { name: new RegExp(`^${escape(i18n.t(`serviceOrders.views.${key}`))}(,|$)`) })

function OrderStandIn() {
  const { id } = useParams<{ id: string }>()
  return <p>order page {id}</p>
}

function install(writable = ALL_GATED_CAPABILITIES, items?: ServiceOrderSummary[]) {
  return installFakeBackend([
    {
      method: 'GET',
      match: /^\/service-orders$/,
      handler: () => ({
        items: items ?? [summary(), summary({ id: 'order-2', orderNumber: 'WA-2026-0407', state: 'cancelled', carStillHere: true, vehicleLabel: 'Audi Q5 · WAUZZZ8R0DA000001', contact: { contactId: 'c-2', label: 'Vreni Iseli' } })],
        nextCursor: null,
        total: 2,
        totalIsEstimate: false,
      }),
    },
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: {
          id: 'user-1', dealershipId: 'dealership-1', firstName: 'Sandra', lastName: 'Keller', email: 'sk@example.ch', phone: null,
          role: 'service_advisor', accessRoles: ['aftersales'], isDealerManager: false, employmentStatus: 'active',
          authIdentityId: 'auth-1', status: 'active', version: 1, createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
        },
        activeDealership: { id: 'dealership-1', legalName: 'Garage Muster AG', status: 'active' },
        memberships: [{ id: 'dealership-1', legalName: 'Garage Muster AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: writable,
      }),
    },
  ])
}

function renderList(route = '/aftersales') {
  renderWithProviders(
    <Routes>
      <Route path="/aftersales" element={<ServiceOrdersListPage />} />
      <Route path="/aftersales/orders/:id" element={<OrderStandIn />} />
      <Route path="/aftersales/orders/:id/closing" element={<p>the page «Abschluss»</p>} />
    </Routes>,
    { route },
  )
}

describe('the workshop order list (KAN-810, D1)', () => {
  it('KAN-1227, KAN-1651: the number, the car with its customer and the workshop status are sized for what they hold', async () => {
    install()
    renderList()
    await screen.findByText('WA-2026-0407')
    // jsdom measures no heading, so a column's minimum is the floor DataGrid writes as the fallback of
    // `var(--…, <floor>px)`: the kit's 120 px, or what `fitChars` asks for in the cell's font.
    const floor = (name: string) => {
      const header = screen.getByRole('columnheader', { name })
      const match = /var\(--[\w-]+,\s*(\d+)px\)/.exec(header.style.minWidth)
      if (!match) throw new Error(`no minimum on «${name}»: ${header.style.minWidth}`)
      return Number(match[1])
    }
    // 16 characters (the longest number a number range issues) of 14 px mono, plus 28 px of padding:
    // «SA-2026-00001» (13) is whole, where the heading's 120 px cut it to «SA-2026-0…».
    expect(floor(i18n.t('serviceOrders.columns.orderNumber'))).toBe(Math.ceil(16 * 14 * 0.61) + 28)
    expect(floor(i18n.t('serviceOrders.columns.orderNumber'))).toBeGreaterThan(Math.ceil(13 * 14 * 0.61) + 28)
    // «ZH 348 117 · Volkswagen Golf» (28) and « · Sandra Zimmermann» in the smaller type (16), in 14 px sans
    // (0.62 em): room for a VIN and ten characters cut the customer behind a car with a plate and a model.
    expect(floor(i18n.t('serviceOrders.columns.vehicleAndContact'))).toBe(Math.ceil((28 + 16) * 14 * 0.62) + 28)
    // The heading's 15 characters and its signs (19) are wider here than the longest badge, «Nicht eingeplant».
    expect(floor(i18n.t('serviceOrders.columns.workshopStatus'))).toBe(Math.ceil(19 * 14 * 0.62) + 28)
  })

  it('a cancelled order whose car is still here stays listed with «Storniert: Fahrzeug steht noch bei uns» (KAN-817, check 41)', async () => {
    install()
    renderList()
    const marked = await screen.findAllByText(i18n.t('serviceOrders.carStillHere'))
    expect(marked).toHaveLength(1)
    const row = marked[0].closest('[role="row"]')
    expect(row).not.toBeNull()
    expect(row!.textContent).toContain('WA-2026-0407')
  })

  it('KAN-862: an order for a car before its VIN carries «VIN fehlt» in its own column, the others none', async () => {
    install(ALL_GATED_CAPABILITIES, [
      summary(),
      summary({
        id: 'order-3', orderNumber: 'WA-2026-0408', vehicleId: null, vehicleConfigurationId: 'configuration-1',
        vinMissing: true, vehicleLabel: 'ZH 862 001 · VW Golf', contact: { contactId: 'c-3', label: 'Laura Bernasconi' },
      }),
    ])
    renderList()
    await screen.findByText('WA-2026-0408')
    // The column's header reads the same words (they also label its filter, «VIN fehlt: ja»): count the rows' badges.
    const marked = screen
      .getAllByText(i18n.t('serviceOrders.vinMissing.badge'))
      .filter((element) => element.closest('[role="columnheader"]') === null)
    expect(marked).toHaveLength(1)
    const row = marked[0].closest('[role="row"]')
    expect(row!.textContent).toContain('WA-2026-0408')
    expect(row!.textContent).toContain('ZH 862 001 · VW Golf')
  })

  it('KAN-862: the «VIN fehlt» filter names the missing VIN, so «ja» means the VIN is missing, in every language', () => {
    const field = gridSchemas['/v1/service-orders'].fields.find((f) => f.field === 'vinMissing')
    expect(field!.labelKey).toBe('serviceOrders.columns.vinMissing')
    // The bundles themselves: the test setup loads German only (English the fallback).
    for (const [lng, bundle] of Object.entries({ de: deOrders, fr: frOrders, it: itOrders, en: enOrders })) {
      expect(bundle.columns.vinMissing, lng).toBe(bundle.vinMissing.badge)
    }
  })

  it('shows each order: number, vehicle · ordering party, state, date and location', async () => {
    install()
    renderList()
    expect(await screen.findByText('WA-2026-0406')).toBeInTheDocument()
    expect(screen.getByText('Mercedes-Benz GLC · W1KBMRB80MN6DTN3X')).toBeInTheDocument()
    expect(screen.getByText('Reto Wyss')).toBeInTheDocument()
    expect(screen.getByText(i18n.t('serviceOrder.state.accepted'))).toBeInTheDocument()
    expect(screen.getByText(i18n.t('serviceOrder.state.cancelled'))).toBeInTheDocument()
    expect(screen.getAllByText('26.11.2026').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Aarau').length).toBe(2)
    // A chip comes with the ticket that builds its fact (Anto, 2026-11-26): KAN-812 brought
    // «Heute erwartet» and «Abholung heute»; KAN-1248 the rest of the slice page's section 4.
    expect(tab('arriving_today')).toBeInTheDocument()
    expect(tab('pick_up_today')).toBeInTheDocument()
  })

  it('KAN-1248: offers the five chips of the slice page in its order, then «Ohne Berater»', async () => {
    install()
    renderList()
    await screen.findByText('WA-2026-0406')
    // KAN-1207: they are the toolbar line's tabs, in the same order.
    const tabs = Array.from(document.querySelectorAll<HTMLElement>('[data-view-tab]')).map((el) => el.getAttribute('data-view-tab'))
    expect(tabs).toEqual(['all', 'arriving_today', 'pick_up_today', 'in_workshop', 'waiting_for_answer', 'ready_for_billing', 'unassigned'])
    expect(['in_workshop', 'waiting_for_answer', 'ready_for_billing'].map((name) => i18n.t(`serviceOrders.views.${name}`))).toEqual([
      'In der Werkstatt',
      'Wartet auf Antwort',
      'Rechnungsbereit',
    ])
  })

  it.each(['in_workshop', 'waiting_for_answer', 'ready_for_billing'])('KAN-1248: the chip %s asks the server, and lives in the URL', async (name) => {
    const backend = install()
    const user = userEvent.setup()
    renderList()
    await screen.findByText('WA-2026-0406')

    await user.click(tab(name))

    await waitFor(() =>
      expect(listCalls(backend).some((c) => c.params.get('chip') === name)).toBe(true),
    )
    expect(tab(name)).toHaveAttribute('aria-pressed', 'true')
  })

  it.each(['de', 'fr', 'it', 'en'])('KAN-1248: «%s» names every chip', async (lng) => {
    await i18n.loadLanguages(lng)
    for (const name of ['in_workshop', 'waiting_for_answer', 'ready_for_billing']) {
      const key = `serviceOrders.views.${name}`
      expect(i18n.exists(key, { lng }), `${lng}:${key}`).toBe(true)
    }
  })

  it('sends the search and the state filter to the server', async () => {
    const user = userEvent.setup()
    const backend = install()
    const filters = JSON.stringify([{ id: 'state:is', fieldId: 'state', type: 'select', condition: 'is', value: 'cancelled' }])
    renderList(`/aftersales?filters=${encodeURIComponent(filters)}`)
    await screen.findByText('WA-2026-0406')
    // KAN-858: the schema's filter field, sent through the list-query layer.
    expect(listCalls(backend).at(-1)!.params.getAll('filter')).toEqual(['state:is:cancelled'])

    await user.type(screen.getByPlaceholderText(i18n.t('serviceOrders.searchPlaceholder')), 'Wyss')
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.get('q')).toBe('Wyss'))
    const last = listCalls(backend).at(-1)!
    expect(last.params.getAll('filter')).toEqual(['state:is:cancelled'])
  })

  it('«ist nicht» on the state is offered and sent since KAN-858; a field the schema does not serve is neither sent nor shown (KAN-458)', async () => {
    const backend = install()
    const filters = JSON.stringify([
      { id: 'state:isNot', fieldId: 'state', type: 'select', condition: 'isNot', value: 'cancelled' },
      { id: 'paymentTerms:is', fieldId: 'paymentTerms', type: 'select', condition: 'is', value: 'at_pick_up' },
    ])
    renderList(`/aftersales?filters=${encodeURIComponent(filters)}`)
    await screen.findByText('WA-2026-0406')
    const calls = listCalls(backend)
    expect(calls.at(-1)!.params.getAll('filter')).toEqual(['state:isNot:cancelled'])
    expect(calls.every((call) => call.params.getAll('filter').every((f) => !f.startsWith('paymentTerms')))).toBe(true)
  })

  it('every visible column sorts server-side, as the served schema says (KAN-848)', async () => {
    const backend = install()
    renderList()
    await screen.findByText('WA-2026-0406')
    expect(listCalls(backend).at(-1)!.params.get('sort')).toBe('createdAt:desc')

    // Visible by default: number, vehicle · ordering party, state, «Kontrolle» (KAN-815), order date,
    // location — each sorts.
    const headers = screen.getAllByRole('columnheader').filter((h) => h.textContent)
    const labels = ['orderNumber', 'vehicleAndContact', 'state', 'qualityCheckFailed', 'vinMissing', 'orderDate', 'location'].map((key) => i18n.t(`serviceOrders.columns.${key}`))
    for (const label of labels) {
      const header = headers.find((h) => h.textContent?.includes(label))
      expect(header, label).toBeDefined()
      expect(header!.getAttribute('aria-sort'), label).not.toBeNull()
    }

    await userEvent.click(headers.find((h) => h.textContent?.includes(i18n.t('serviceOrders.columns.vehicleAndContact')))!)
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.get('sort')).toBe('vehicleLabel:asc'))
    await userEvent.click(headers.find((h) => h.textContent?.includes(i18n.t('serviceOrders.columns.state')))!)
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.get('sort')).toBe('state:asc'))
  })

  it('the order\'s other facts are columns, hidden by default and offered in the column panel (KAN-858, ADR-060)', async () => {
    install()
    renderList()
    await screen.findByText('WA-2026-0406')
    const shown = screen.getAllByRole('columnheader').map((h) => h.textContent ?? '')
    // KAN-942: the car's VIN, compared whole («VIN fehlt» is a column shown).
    expect(shown.map((text) => text.trim())).not.toContain(i18n.t('serviceOrders.columns.vehicleVin'))
    for (const key of ['invoiceRecipient', 'driver', 'costCeiling', 'cancelReason', 'updatedAt']) {
      expect(shown.some((text) => text.includes(i18n.t(`serviceOrders.columns.${key}`))), key).toBe(false)
    }
    await userEvent.click(screen.getByRole('button', { name: i18n.t('common.gridToolbar.view') }))
    for (const key of ['vehicleVin', 'invoiceRecipient', 'driver', 'dropOffAt', 'pickUpAt', 'costCeiling', 'readyForBillingAt', 'cancelledAt', 'cancelReason', 'updatedAt']) {
      expect(await screen.findByText(i18n.t(`serviceOrders.columns.${key}`)), key).toBeInTheDocument()
    }
  })

  it('a sort from the URL on a field the API does not sort by is not sent', async () => {
    const backend = install()
    renderList('/aftersales?sort=paymentTerms:asc')
    await screen.findByText('WA-2026-0406')
    expect(listCalls(backend).every((call) => call.params.get('sort') !== 'paymentTerms:asc')).toBe(true)
  })

  it('a sort from the URL on a served field is sent: the ordering party (KAN-848)', async () => {
    const backend = install()
    renderList('/aftersales?sort=contactLabel:desc')
    await screen.findByText('WA-2026-0406')
    expect(listCalls(backend).at(-1)!.params.get('sort')).toBe('contactLabel:desc')
  })

  it('a failed read of the grid schema is said, not an endless skeleton (KAN-848)', async () => {
    installFakeBackend([
      { method: 'GET', match: /^\/service-orders\/grid-schema$/, handler: () => status(503, { error: { code: 'unavailable', message: 'down', details: null } }) },
    ])
    renderList()
    expect(await screen.findByText(i18n.t('serviceOrders.loadError'))).toBeInTheDocument()
  })

  it('a row opens its order', async () => {
    const user = userEvent.setup()
    install()
    renderList()
    await screen.findByText('WA-2026-0406')
    const [menuButton] = screen.getAllByRole('button', { name: i18n.t('common.rowActionsLabel') })
    await user.click(menuButton)
    await user.click(await screen.findByRole('menuitem', { name: new RegExp(i18n.t('serviceOrder.actions.open')) }))
    expect(await screen.findByText('order page order-1')).toBeInTheDocument()
  })

  it('«Abschluss» of a row opens the order\'s closing page (KAN-1266)', async () => {
    const user = userEvent.setup()
    install()
    renderList()
    await screen.findByText('WA-2026-0406')
    const [menuButton] = screen.getAllByRole('button', { name: i18n.t('common.rowActionsLabel') })
    await user.click(menuButton)
    await user.click(await screen.findByRole('menuitem', { name: i18n.t('serviceOrderClosing.title') }))
    expect(await screen.findByText('the page «Abschluss»')).toBeInTheDocument()
  })

  it('a row menu ends its navigate group in «In neuem Tab öffnen» and «Link kopieren» (FR-UI-05, KAN-947)', async () => {
    const user = userEvent.setup()
    const writeText = vi.spyOn(navigator.clipboard, 'writeText')
    const open = vi.spyOn(window, 'open').mockReturnValue(null)
    install()
    renderList()
    await screen.findByText('WA-2026-0406')
    const [menuButton] = screen.getAllByRole('button', { name: i18n.t('common.rowActionsLabel') })
    await user.click(menuButton)
    await screen.findByRole('menu')
    const names = screen.getAllByRole('menuitem').map((item) => item.textContent)
    expect(names.slice(0, 3)).toEqual([
      i18n.t('serviceOrder.actions.open'),
      i18n.t('common.rowMenuLink.openInNewTab'),
      i18n.t('common.rowMenuLink.copyLink'),
    ])
    await user.click(screen.getByRole('menuitem', { name: i18n.t('common.rowMenuLink.openInNewTab') }))
    expect(open).toHaveBeenCalledWith('/aftersales/orders/order-1', '_blank', 'noopener')
    open.mockRestore()

    await user.click(menuButton)
    await user.click(await screen.findByRole('menuitem', { name: i18n.t('common.rowMenuLink.copyLink') }))
    expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/aftersales/orders/order-1`)
    expect(await screen.findByRole('menuitem', { name: i18n.t('common.rowMenuLink.linkCopied') })).toBeInTheDocument()
  })

  it('a cancelled order’s «Auftrag stornieren» is disabled with its reason', async () => {
    const user = userEvent.setup()
    install()
    renderList()
    await screen.findByText('WA-2026-0407')
    const menuButtons = screen.getAllByRole('button', { name: i18n.t('common.rowActionsLabel') })
    await user.click(menuButtons[1])
    const cancel = await screen.findByRole('menuitem', { name: new RegExp(i18n.t('serviceOrder.actions.cancel')) })
    expect(cancel).toHaveAttribute('data-disabled', 'true')
    expect(screen.getByText(i18n.t('serviceOrder.actions.cancelNotInState.cancelled'))).toBeInTheDocument()
  })

  it('«Neuer Auftrag» and «Auftrag stornieren» are hidden from a role that may not write orders (ADR-104)', async () => {
    const user = userEvent.setup()
    install(ALL_GATED_CAPABILITIES.filter((capability) => capability !== 'service_orders'))
    renderList()
    await screen.findByText('WA-2026-0406')
    expect(screen.queryByRole('button', { name: i18n.t('serviceOrders.newOrder') })).not.toBeInTheDocument()
    const [menuButton] = screen.getAllByRole('button', { name: i18n.t('common.rowActionsLabel') })
    await user.click(menuButton)
    await screen.findByRole('menuitem', { name: new RegExp(i18n.t('serviceOrder.actions.open')) })
    expect(screen.queryByRole('menuitem', { name: new RegExp(i18n.t('serviceOrder.actions.cancel')) })).not.toBeInTheDocument()
  })

  it('KAN-1136: a row whose order has no group that can take an answer disables «Antwort erfassen» with its reason', async () => {
    install(ALL_GATED_CAPABILITIES, [summary({ hasAnswerableJob: false })])
    const user = userEvent.setup()
    renderList()
    await screen.findByText('WA-2026-0406')

    await user.click(screen.getByRole('button', { name: i18n.t('common.rowActionsLabel') }))

    const recordAnswer = (n: string) => n.startsWith(i18n.t('serviceOrder.actions.recordAnswer'))
    expect(await screen.findByRole('menuitem', { name: recordAnswer })).toBeDisabled()
    expect(screen.getByText(i18n.t('serviceOrder.answer.noJobs'))).toBeInTheDocument()
  })

  it('KAN-1136: a row whose order has a group that can take an answer keeps «Antwort erfassen» enabled', async () => {
    install(ALL_GATED_CAPABILITIES, [summary()])
    const user = userEvent.setup()
    renderList()
    await screen.findByText('WA-2026-0406')

    await user.click(screen.getByRole('button', { name: i18n.t('common.rowActionsLabel') }))

    const recordAnswer = (n: string) => n.startsWith(i18n.t('serviceOrder.actions.recordAnswer'))
    expect(await screen.findByRole('menuitem', { name: recordAnswer })).toBeEnabled()
  })
})

// ui-formats.md: a date-only value (the order date, a backend dt.date) names a calendar day and
// renders the same day west of Greenwich too — the case `new Date('2026-11-26')` gets wrong.
describe('the order date is a calendar day (KAN-810, ui-formats.md)', () => {
  let tz: string | undefined
  beforeAll(() => {
    tz = process.env.TZ
    process.env.TZ = 'Pacific/Honolulu'
  })
  afterAll(() => {
    if (tz === undefined) delete process.env.TZ
    else process.env.TZ = tz
  })

  it('KAN-812: the row menu carries «Einplanen» and «Nicht erschienen», disabled with the server\'s reason (ADR-061)', async () => {
    install()
    const user = userEvent.setup()
    renderList()
    await screen.findByText('WA-2026-0406')

    const [menuButton] = screen.getAllByRole('button', { name: i18n.t('common.rowActionsLabel') })
    await user.click(menuButton)

    expect(await screen.findByRole('menuitem', { name: (n) => n.startsWith(i18n.t('serviceOrder.actions.plan')) })).toBeEnabled()
    expect(screen.getByRole('menuitem', { name: (n) => n.startsWith(i18n.t('serviceOrder.noShow.action')) })).toBeDisabled()
    expect(screen.getByText(i18n.t('serviceOrder.noShow.refusal.service_order_no_show_no_appointment'))).toBeInTheDocument()
  })

  it('KAN-812: a chip asks the server for the orders arriving today, and lives in the URL', async () => {
    const backend = install()
    const user = userEvent.setup()
    renderList()
    await screen.findByText('WA-2026-0406')

    await user.click(tab('arriving_today'))

    await waitFor(() =>
      expect(listCalls(backend).some((c) => c.params.get('chip') === 'arriving_today')).toBe(true),
    )
    await user.click(tab('pick_up_today'))
    await waitFor(() =>
      expect(listCalls(backend).some((c) => c.params.get('chip') === 'pick_up_today')).toBe(true),
    )
  })

  it('KAN-866: «Ohne Berater» asks the server for open orders nobody is responsible for', async () => {
    const backend = install()
    const user = userEvent.setup()
    renderList()
    await screen.findByText('WA-2026-0406')

    await user.click(tab('unassigned'))

    await waitFor(() =>
      expect(listCalls(backend).some((c) => c.params.get('chip') === 'unassigned')).toBe(true),
    )
  })

  it('shows 26.11.2026 under Pacific/Honolulu', async () => {
    install()
    renderList()
    expect((await screen.findAllByText('26.11.2026')).length).toBeGreaterThan(0)
    expect(screen.queryByText('25.11.2026')).not.toBeInTheDocument()
  })
})

// KAN-902: D1 reads an order's instants on the Betrieb's clock (Europe/Zurich), as the order page
// does since KAN-898 — never in the browser's zone.
describe('the order list reads its times in Zurich (KAN-902)', () => {
  let tz: string | undefined
  beforeAll(() => {
    tz = process.env.TZ
    process.env.TZ = 'America/New_York'
  })
  afterAll(() => {
    if (tz === undefined) delete process.env.TZ
    else process.env.TZ = tz
  })

  it('«Angelegt» and the other instant columns show the Zurich wall clock under America/New_York', async () => {
    install(ALL_GATED_CAPABILITIES, [summary({ dropOffAt: '2026-11-27T06:30:00Z' })])
    const user = userEvent.setup()
    renderList()
    await screen.findByText('WA-2026-0406')
    await user.click(screen.getByRole('button', { name: i18n.t('common.gridToolbar.view') }))
    for (const key of ['createdAt', 'dropOffAt', 'updatedAt']) {
      await user.click(screen.getByRole('checkbox', { name: new RegExp(`^${i18n.t(`serviceOrders.columns.${key}`)}$`) }))
    }
    // 08:10Z is 09:10 in Zurich (03:10 in New York); 06:30Z is 07:30; 09:30Z is 10:30.
    expect(await screen.findByText('26.11.2026 09:10')).toBeInTheDocument()
    expect(screen.getByText('27.11.2026 07:30')).toBeInTheDocument()
    expect(screen.getByText('26.11.2026 10:30')).toBeInTheDocument()
    expect(screen.queryByText(/03:10/)).not.toBeInTheDocument()
  })
})

// KAN-1107: a saved view's sort and filters both reach the URL, over a sort it already held.
describe('the workshop order list — applying a saved view (KAN-1107)', () => {
  it('puts both the view’s sort and its filters into the URL', async () => {
    const predicate: FilterPredicate = { id: 'p1', fieldId: 'state', type: 'select', condition: 'is', value: 'open' }
    seedSavedView('serviceOrders.list', { id: 'v1', name: 'Offene', snapshot: { sort: [{ field: 'orderNumber', direction: 'desc' }], filters: [predicate] } })
    install()
    renderWithProviders(
      <>
        <SavedViewUrlProbe />
        <ServiceOrdersListPage />
      </>,
      { route: '/aftersales?sort=createdAt:asc' },
    )

    // KAN-1207: an own view is a tab of the toolbar line.
    await userEvent.setup().click(await screen.findByRole('button', { name: /^Offene/ }))
    await expectViewInUrl('orderNumber:desc', [predicate])
  })
})
