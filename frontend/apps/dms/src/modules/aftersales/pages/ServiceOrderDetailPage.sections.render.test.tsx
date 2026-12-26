// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend } from '../../../test/fakeBackend'
import type { OrderPlanningRead, ServiceOrderRead, StayRead } from '../../../api/types'
import { ServiceOrderDetailPage } from './ServiceOrderDetailPage'
import { HISTORY, ORDER_ID, order, plannedOnTwoPeople, planning } from '../test/serviceOrderFixtures'

// KAN-1266 (ADR-380 (9); Anto, 22. to 24.12.2026): the workshop order is one page. Every former tab
// is a section in the tabs' order; the positions and the section of the next step are open, every
// other one is folded and says where it stands; `?tab=…` opens the page at its section; «Verlauf»
// opens over the page.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)

const HERE: StayRead = {
  id: 'stay-1', arrivedAt: '2026-11-27T07:30:00Z', arrivedBy: 'user-1', arrivedByLabel: 'Sandra Keller', arrivalChannel: 'desk',
  arrivalMileage: 63100, previousMileage: 63000, mileageBelowPrevious: false, keyTag: null, parkingPlace: null, remark: null,
  departedAt: null, orders: [{ id: ORDER_ID, orderNumber: 'WA-2026-0406', state: 'accepted' }],
}

function install(current: ServiceOrderRead, writable: string[] = ALL_GATED_CAPABILITIES) {
  return installFakeBackend([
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
    { method: 'GET', match: new RegExp(`^/service-orders/${ORDER_ID}$`), handler: () => current },
    { method: 'GET', match: /\/history$/, handler: () => HISTORY },
    { method: 'GET', match: /\/clocks$/, handler: () => [] },
    { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [] }) },
  ])
}

function renderPage(search = '') {
  renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
      <Route path="/aftersales/orders/:id/closing" element={<p>the page «Abschluss»</p>} />
    </Routes>,
    { route: `/aftersales/orders/${ORDER_ID}${search}` },
  )
}

const SECTIONS = ['positions', 'parts', 'overview', 'planning', 'reception', 'work']
const title = (id: string) => t(`serviceOrder.tabs.${id}`)
const section = (id: string) => screen.findByRole('region', { name: title(id) })
/** The fold button of a section, null on one that does not fold. */
const fold = async (id: string) => within(await section(id)).queryByRole('button', { name: title(id) })

describe('the order page\'s sections (KAN-1266)', () => {
  it('stand in the order the tabs had; the positions and the next step\'s section are open and do not fold', async () => {
    const backend = install(order({ stay: HERE, workshopStatus: 'in_work', planning: plannedOnTwoPeople(), dropOffAt: '2026-12-01T06:30:00Z' }))
    renderPage()

    await section('positions')
    const shown = screen.getAllByRole('region').map((region) => region.getAttribute('data-section')).filter(Boolean)
    expect(shown).toEqual(SECTIONS)
    expect(await fold('positions')).toBeNull()
    expect(screen.getByTestId('job-job-1')).toBeVisible()
    // The work runs: the header has no button, and «Arbeit & Zeit» is the section it is about.
    expect(await fold('work')).toBeNull()
    expect(await screen.findByTestId('work-time-tab')).toBeVisible()

    for (const id of ['parts', 'overview', 'planning', 'reception']) expect(await fold(id), id).toHaveAttribute('aria-expanded', 'false')
    expect(await section('parts')).toHaveTextContent(t('serviceOrderPage.sections.noParts'))
    expect(await section('overview')).toHaveTextContent('Rechnung an Reto Wyss')
    expect(await section('planning')).toHaveTextContent('1 Planeintrag · Annahme 01.12.2026 07:30')
    expect(await section('reception')).toHaveTextContent('Da seit 27.11.2026 08:30')
    // A folded section reads nothing of its own.
    expect(backend.callsTo(/\/billing$/, 'GET')).toHaveLength(0)
  })

  it('a folded section opens on a press, shows what the tab showed, and folds again', async () => {
    const user = userEvent.setup()
    install(order())
    renderPage()

    const toggle = (await fold('overview')) as HTMLElement
    await user.click(toggle)
    expect(screen.getByTestId('party-invoiceRecipient')).toHaveTextContent('Reto Wyss')
    expect(await section('overview')).not.toHaveTextContent('Rechnung an Reto Wyss')
    await user.click(toggle)
    expect(screen.getByTestId('party-invoiceRecipient')).not.toBeVisible()
  })

  it('says what is wrong in the line of a folded section: the VIN missing, the failed check, nothing planned', async () => {
    install(order({ waitingForAnswer: true, vinMissing: true, qualityCheckFailed: true }))
    renderPage()

    expect(await section('overview')).toHaveTextContent('Rechnung an Reto Wyss · VIN fehlt')
    expect(await section('work')).toHaveTextContent('0 von 1 Arbeit erledigt · Kontrolle nicht bestanden')
    expect(await section('planning')).toHaveTextContent('Keine Arbeit eingeplant')
    expect(await section('reception')).toHaveTextContent('Das Fahrzeug ist noch nicht da')
  })

  // «Noch keine Arbeit eingeplant» stood beside the ticked step «Eingeplant» once the work was done
  // before its time: that gives its booking back to the planner.
  it.each([
    ['of a group', (row: OrderPlanningRead): OrderPlanningRead => row],
    ['of a group deleted since', (row: OrderPlanningRead): OrderPlanningRead => ({ ...row, jobs: [], detachedBookings: row.jobs[0].bookings })],
  ])('«Planung» once the booked work %s was given back: none any more, never «not yet»', async (_whose, as) => {
    const plan = plannedOnTwoPeople()
    const [job] = plan.jobs
    const released = as({ ...plan, jobs: [{ ...job, bookings: job.bookings.map((booking) => ({ ...booking, status: 'released' as const })) }] })
    install(order({ stay: HERE, workshopStatus: 'work_done', qualityCheckRefusal: 'service_order_check_not_needed', planning: released }))
    renderPage()

    expect(await section('planning')).toHaveTextContent('Keine Arbeit mehr eingeplant')
    const step = within(await screen.findByRole('list', { name: t('serviceOrderPage.progress.label') })).getByText('Eingeplant').closest('li')
    expect(step).toHaveAttribute('data-step-state', 'done')
  })

  it('counts the started work of a group deleted since, which the planner keeps', async () => {
    const plan = plannedOnTwoPeople()
    install(order({ stay: HERE, workshopStatus: 'in_work', planning: { ...plan, jobs: [], detachedBookings: plan.jobs[0].bookings } }))
    renderPage()
    expect(await section('planning')).toHaveTextContent('1 Planeintrag')
  })

  it('a cancelled order whose car never came: none was received, folded and open, never «not yet»', async () => {
    const user = userEvent.setup()
    install(order({ state: 'cancelled', workshopStatus: null }))
    renderPage()

    const reception = await section('reception')
    expect(reception).toHaveTextContent('Kein Fahrzeug angenommen')
    await user.click((await fold('reception')) as HTMLElement)
    expect(within(reception).getByText('Es wurde kein Fahrzeug angenommen.')).toBeVisible()
    expect(reception).not.toHaveTextContent('noch nicht da')
  })

  it.each([
    ['a cancelled order whose group was never accepted', (jobs: ServiceOrderRead['jobs']): Partial<ServiceOrderRead> => ({
      state: 'cancelled', workshopStatus: null, jobs: jobs.map((job) => ({ ...job, answerState: 'waiting' })),
    })],
    ['a car handed over without any work', (jobs: ServiceOrderRead['jobs']): Partial<ServiceOrderRead> => ({
      state: 'ready_for_billing', workshopStatus: null, stay: { ...HERE, departedAt: '2026-11-28T15:00:00Z', departureKind: 'handover' },
      jobs: jobs.map((job) => ({ ...job, positions: [] })),
    })],
  ])('«Arbeit & Zeit» without accepted work never says «not yet»: %s', async (_which, as) => {
    install(order(as(order().jobs)))
    renderPage()

    const work = await section('work')
    expect(work).toHaveTextContent('Keine Arbeit zugesagt')
    await act(() => i18n.changeLanguage('en'))
    expect(work).toHaveTextContent('No work accepted')
    expect(work).not.toHaveTextContent('yet')
    await act(() => i18n.changeLanguage('de'))
  })

  it('«Planung» offers «Einplanen» per group as today, outlined (criterion 4)', async () => {
    install(order({ stay: HERE, workshopStatus: 'in_work' }))
    renderPage('?tab=planning')

    const book = await screen.findByRole('button', { name: t('serviceOrder.planning.book') })
    expect(within(screen.getByTestId('planning-job-job-1')).getByRole('button', { name: t('serviceOrder.planning.book') })).toBe(book)
    expect(book).toBeEnabled()
    expect(book).toHaveAttribute('data-variant', 'default')
  })
})

describe('the addresses of the former tabs (KAN-1266, criterion 3)', () => {
  const scrolledTo: (string | null)[] = []
  beforeEach(() => {
    scrolledTo.length = 0
    vi.spyOn(Element.prototype, 'scrollIntoView').mockImplementation(function (this: Element) {
      scrolledTo.push(this.getAttribute('data-section'))
    })
  })
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it.each(SECTIONS)('?tab=%s opens the page at its section', async (id) => {
    install(order({ stay: HERE, workshopStatus: 'in_work' }))
    renderPage(`?tab=${id}`)

    await waitFor(() => expect(scrolledTo).toEqual([id]))
    const toggle = await fold(id)
    if (toggle) expect(toggle).toHaveAttribute('aria-expanded', 'true')
  })

  it('?tab=billing, the former tab «Verrechnung», opens the page «Abschluss»', async () => {
    install(order({ stay: HERE, workshopStatus: 'work_done' }))
    renderPage('?tab=billing')
    expect(await screen.findByText('the page «Abschluss»')).toBeInTheDocument()
  })

  it('a word that names no section opens the page at its top', async () => {
    install(order())
    renderPage('?tab=nonsense')
    await section('positions')
    expect(scrolledTo).toEqual([])
  })

  it('«Einplanen» of the overflow brings «Planung» into view', async () => {
    const user = userEvent.setup()
    install(order())
    renderPage()

    await section('planning')
    await user.click(screen.getByRole('button', { name: t('common.moreActions') }))
    await user.click(await screen.findByRole('menuitem', { name: (name) => name.startsWith(t('serviceOrder.actions.plan')) }))
    expect(await fold('planning')).toHaveAttribute('aria-expanded', 'true')
    expect(scrolledTo).toEqual(['planning'])
  })
})

describe('«Verlauf» over the page (KAN-1266)', () => {
  it('is an entry of «⋯», for a reader too, and closes back onto the page', async () => {
    const user = userEvent.setup()
    const backend = install(order(), [])
    renderPage()

    await section('positions')
    expect(backend.callsTo(/\/history$/, 'GET')).toHaveLength(0)
    await user.click(screen.getByRole('button', { name: t('common.moreActions') }))
    await user.click(await screen.findByRole('menuitem', { name: t('serviceOrder.history.title') }))
    const dialog = await screen.findByRole('dialog', { name: t('serviceOrder.history.title') })
    expect(await within(dialog).findByText('Marc Perrin')).toBeInTheDocument()

    await user.click(within(dialog).getByRole('button', { name: t('common.overlay.close') }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(await section('positions')).toBeVisible()
  })

  it('?tab=history opens it', async () => {
    install(order())
    renderPage('?tab=history')
    expect(await screen.findByRole('dialog', { name: t('serviceOrder.history.title') })).toBeInTheDocument()
  })
})

describe('the progress line (KAN-1266)', () => {
  const steps = async () => within(await screen.findByRole('list', { name: t('serviceOrderPage.progress.label') })).getAllByRole('listitem')

  it('names the seven steps, ticks what happened and marks the first that did not', async () => {
    install(order({ stay: HERE, workshopStatus: 'in_work' }))
    renderPage()

    const line = await steps()
    expect(line.map((step) => step.querySelector('span:not([aria-hidden])')?.textContent)).toEqual([
      'Zugesagt', 'Eingeplant', 'Fahrzeug ist da', 'In Arbeit', 'Kontrolliert', 'Rechnungsbereit', 'Übergeben',
    ])
    expect(line.map((step) => step.getAttribute('data-step-state'))).toEqual(['done', 'current', 'done', 'open', 'open', 'open', 'open'])
    expect(line[1]).toHaveAttribute('aria-current', 'step')
  })

  it.each([
    ['cancelled', () => order({ state: 'cancelled' }), 'Storniert'],
    [
      'a no-show',
      () =>
        order({
          planning: planning({
            noShow: { id: 'n-1', missedDropOffAt: '2026-12-01T06:30:00Z', markedAt: '2026-12-01T09:00:00Z', markedBy: 'user-1', markedByLabel: 'Sandra Keller', endedAt: null, endedReason: null },
          }),
        }),
      'Nicht erschienen',
    ],
  ])('%s: the line is grey and carries the state\'s badge', async (_state, current, badge) => {
    install(current())
    renderPage()

    const line = await steps()
    const wrapper = line[0].closest('[data-muted]') as HTMLElement
    expect(within(wrapper).getByText(badge)).toBeVisible()
    expect(line.some((step) => step.hasAttribute('aria-current'))).toBe(false)
  })
})
