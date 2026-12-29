// @vitest-environment jsdom
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import gridSchemas from '../../../api/gridSchemas.json'
import type { ServiceOrderRead } from '../../../api/types'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, type FakeBackend } from '../../../test/fakeBackend'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { seedSavedView } from '../../../test/savedViewUrl'
import { buildServiceOrderRowMenu } from '../components/serviceOrderRowMenu'
import { HISTORY, JOB_ID, ORDER_ID, order, summary } from '../test/serviceOrderFixtures'
import { ServiceOrderDetailPage } from './ServiceOrderDetailPage'
import { ServiceOrdersListPage } from './ServiceOrdersListPage'

// KAN-950 (Anto, 2026-12-25, answer C3): «Nicht eingeplant» is the first workshop status, an ordinary
// value of the list's column and filter; a cancelled order whose car never came shows «Storniert» alone.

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

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const NOT_PLANNED = 'Nicht eingeplant'
/** The words the server's statuses read as, in the UI language. */
const statusWords = () =>
  ['not_planned', 'planned', 'car_here', 'in_work', 'work_done', 'checked', 'ready_for_pickup', 'handed_over'].map((status) =>
    t(`serviceOrder.workshopStatus.${status}`),
  )
const listCalls = (backend: FakeBackend) => backend.callsTo(/^\/service-orders$/, 'GET').filter((c) => c.params.get('limit') !== '1')
const row = (number: string) => screen.getByText(number).closest<HTMLElement>('[role="row"]')!

function installList() {
  return installFakeBackend([
    {
      method: 'GET',
      match: /^\/service-orders$/,
      handler: () => ({
        items: [
          summary({ workshopStatus: 'not_planned' }),
          summary({ id: 'order-2', orderNumber: 'WA-2026-0407' }),
          summary({ id: 'order-3', orderNumber: 'WA-2026-0408', state: 'cancelled', workshopStatus: null }),
        ],
        nextCursor: null,
        total: 3,
        totalIsEstimate: false,
      }),
    },
  ])
}

function installOrder(current: ServiceOrderRead) {
  installFakeBackend([
    { method: 'GET', match: new RegExp(`^/service-orders/${ORDER_ID}$`), handler: () => current },
    { method: 'GET', match: /\/history$/, handler: () => HISTORY },
    { method: 'GET', match: /\/planning\/resources$/, handler: () => ({ items: [] }) },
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
        writableCapabilities: ALL_GATED_CAPABILITIES,
      }),
    },
  ])
}

function renderOrder(search = '') {
  renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
    </Routes>,
    { route: `/aftersales/orders/${ORDER_ID}${search}` },
  )
}

afterEach(() => window.localStorage.clear())

describe('the workshop order list: «Nicht eingeplant» (KAN-950)', () => {
  it('reads «Nicht eingeplant» in grey like «Eingeplant»; a cancelled order whose car never came has no workshop badge', async () => {
    installList()
    renderWithProviders(<ServiceOrdersListPage />, { route: '/aftersales' })
    await screen.findByText('WA-2026-0406')

    const waiting = within(row('WA-2026-0406')).getByText(NOT_PLANNED)
    const planned = within(row('WA-2026-0407')).getByText(t('serviceOrder.workshopStatus.planned'))
    expect(waiting.style.backgroundColor).toBe(planned.style.backgroundColor)
    expect(waiting.style.color).toBe(planned.style.color)

    const cancelled = within(row('WA-2026-0408'))
    expect(cancelled.getByText(t('serviceOrder.state.cancelled'))).toBeInTheDocument()
    for (const words of statusWords()) expect(cancelled.queryByText(words), words).toBeNull()
  })

  it('the filter «Werkstattstatus» offers it first, and a saved view on it asks the server for it', async () => {
    const field = gridSchemas['/v1/service-orders'].fields.find((f) => f.field === 'workshopStatus')!
    expect(field.options!.slice(0, 2)).toEqual([
      { labelKey: 'serviceOrder.workshopStatus.not_planned', value: 'not_planned' },
      { labelKey: 'serviceOrder.workshopStatus.planned', value: 'planned' },
    ])

    seedSavedView('serviceOrders.list', {
      id: 'v-1',
      name: 'Noch einplanen',
      snapshot: { filters: [{ id: 'workshopStatus:is', fieldId: 'workshopStatus', type: 'select', condition: 'is', value: 'not_planned' }] },
    })
    const user = userEvent.setup()
    const backend = installList()
    renderWithProviders(<ServiceOrdersListPage />, { route: '/aftersales' })
    await screen.findByText('WA-2026-0406')

    await user.click(screen.getByRole('button', { name: /^Noch einplanen/ }))
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.getAll('filter')).toEqual(['workshopStatus:is:not_planned']))
    expect(screen.getByRole('button', { name: /^Noch einplanen/ })).toHaveAttribute('aria-pressed', 'true')
  })
})

describe('the workshop order page: «Nicht eingeplant» (KAN-950)', () => {
  it('shows the status in its header', async () => {
    installOrder(order({ workshopStatus: 'not_planned' }))
    renderOrder()
    expect(await screen.findByText(NOT_PLANNED)).toBeInTheDocument()
  })

  it('shows «Storniert» alone for a cancelled order whose car never came', async () => {
    installOrder(order({ state: 'cancelled', workshopStatus: null }))
    renderOrder()
    expect((await screen.findAllByText(t('serviceOrder.state.cancelled'))).length).toBeGreaterThan(0)
    // The two statuses of a car that is not here; «Fahrzeug ist da» is also the page's own action. The
    // progress line's step «Eingeplant» is the same word as the status (KAN-1901): it is no badge.
    const progress = screen.getByRole('list', { name: t('serviceOrderPage.progress.label') })
    for (const status of ['not_planned', 'planned']) {
      const outsideTheLine = screen.queryAllByText(t(`serviceOrder.workshopStatus.${status}`)).filter((el) => !progress.contains(el))
      expect(outsideTheLine, status).toEqual([])
    }
  })

  it('the planning tab says of a group without a booking that no work is planned for it', async () => {
    installOrder(order({ workshopStatus: 'not_planned' }))
    renderOrder('?tab=planning')
    const job = await screen.findByTestId(`planning-job-${JOB_ID}`)
    expect(within(job).getByText('Für diese Gruppe ist noch keine Arbeit eingeplant.')).toBeInTheDocument()
  })

  // KAN-1653: a finished or cancelled order said «noch keine Arbeit», as if some were still to come.
  it.each(['ready_for_billing', 'cancelled'] as const)('the planning tab of an order %s says that no work was planned', async (state) => {
    installOrder(order({ state, workshopStatus: state === 'cancelled' ? null : 'handed_over' }))
    renderOrder('?tab=planning')
    const job = await screen.findByTestId(`planning-job-${JOB_ID}`)
    expect(within(job).getByText('Für diese Gruppe war keine Arbeit eingeplant.')).toBeInTheDocument()
    expect(within(job).queryByText(/noch keine Arbeit/)).toBeNull()
  })

  it('the planning tab of a cancelled order without a group says that no work was planned', async () => {
    const cancelled = order({ state: 'cancelled', workshopStatus: null, jobs: [] })
    installOrder({ ...cancelled, planning: { ...cancelled.planning, jobs: [] } })
    renderOrder('?tab=planning')
    expect(await screen.findByText('Der Auftrag hat keine Gruppe; es war keine Arbeit eingeplant.')).toBeInTheDocument()
  })

  it('«Fahrzeug ist da» is offered while the order is not planned: a walk-in', () => {
    const menu = buildServiceOrderRowMenu(t, { state: 'accepted', workshopStatus: 'not_planned', hasAnswerableJob: true }, { onArrive: () => undefined })
    const arrive = menu.edit!.find((item) => item.label === t('serviceOrder.arrival.title'))!
    expect(arrive.disabled).toBe(false)
  })
})

describe('the words in every language (KAN-950)', () => {
  beforeAll(async () => {
    for (const lng of ['fr', 'it', 'en']) await i18n.loadLanguages(lng)
  })

  it.each([
    ['de', NOT_PLANNED, 'Für diese Gruppe ist noch keine Arbeit eingeplant.'],
    ['fr', 'Non planifié', 'Aucun travail n’est encore planifié pour ce groupe.'],
    ['it', 'Non pianificato', 'Per questo gruppo non è ancora pianificato alcun lavoro.'],
    ['en', 'Not planned', 'No work is planned for this group yet.'],
  ])('%s', (lng, status, nothingPlanned) => {
    const words = i18n.getFixedT(lng)
    expect(words('serviceOrder.workshopStatus.not_planned')).toBe(status)
    expect(words('serviceOrder.planning.nothingPlanned')).toBe(nothingPlanned)
  })

  // KAN-1653: «Arbeitsposition» in one place, «Position» everywhere else.
  it.each([
    ['de', /Arbeitsposition/i],
    ['fr', /positions? de travail/i],
    ['it', /posizion[ei] di lavoro/i],
    ['en', /labour positions?/i],
  ])('%s: the order has one word for the position', (lng, second) => {
    const texts = (node: unknown): string[] =>
      typeof node === 'string' ? [node] : Object.values((node ?? {}) as Record<string, unknown>).flatMap(texts)
    for (const namespace of ['serviceOrder', 'serviceOrderPage', 'serviceOrderBilling']) {
      const all = texts(i18n.getResource(lng, 'translation', namespace))
      expect(all.length, namespace).toBeGreaterThan(5)
      expect(all.filter((text) => second.test(text)), namespace).toEqual([])
    }
  })
})
