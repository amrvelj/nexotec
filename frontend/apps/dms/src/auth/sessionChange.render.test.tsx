// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useLayoutEffect } from 'react'
import { Link, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import i18n from '../i18n'
import { createQueryClient } from '../api/queryClient'
import gridSchemas from '../api/gridSchemas.json'
import { ProtectedRoute } from '../shared/routes/ProtectedRoute'
import { StockListPage } from '../modules/stock/pages/StockListPage'
import { SalesListPage } from '../modules/sales/pages/SalesListPage'
import { ValuationsListPage } from '../modules/valuation/pages/ValuationsListPage'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, ALL_READABLE_MODULES, installFakeBackend, status, type FakeRequest } from '../test/fakeBackend'
import { renderWithProviders } from '../test/renderWithProviders'
import { useAuth } from './AuthContext'

// KAN-1613, KAN-872: what the app holds belongs to one person in one Betrieb. After a switch, a sign-out or another
// user's sign-in, neither the rows nor the column registry of the one before stay: a list shows and asks for nothing
// of it. Betrieb «Nord» shows this person its prices, «Süd» does not («ohne Preise»). Mounted with the app's own query
// client, whose cache outlives a screen — the harness's default would hide the fault.

// jsdom has no layout: render every row.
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

type Betrieb = 'nord' | 'sued'
const BETRIEBE = {
  nord: { id: 'nord', legalName: 'Garage Nord AG', status: 'active' },
  sued: { id: 'sued', legalName: 'Garage Süd AG', status: 'active' },
}
const NOW = '2026-12-01T09:00:00Z'

interface ListUnderTest {
  route: string
  path: string
  /** The figures «ohne Preise» withholds, the first one with its column's heading. */
  withheld: string[]
  heading: string
  loadError: string
  row: Record<Betrieb, { text: string; item: unknown }>
}

const car = (betrieb: Betrieb, stockNumber: string) => {
  const priced = betrieb === 'nord'
  return {
    text: stockNumber,
    item: {
      id: `car-${betrieb}`, stockNumber, vehicleLabel: 'VW Golf VIII', vin: 'WVWZZZCDZMW123456', vehicleId: null, condition: 'used',
      conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', ageingBucket: 'green', daysInStock: 12,
      odometerKm: 42300, listPrice: '42700.00', effectivePrice: '27900.00', locationLabel: 'Bern', purchaseDate: '2026-12-01',
      purchasePrice: priced ? '20000.00' : null, notionalInputTaxAmount: null, valuationRefAmount: null,
      costBasis: priced ? '20000.00' : null, margin: priced ? '7900.00' : null, marginPercent: priced ? '28.3' : null,
      createdAt: NOW, updatedAt: NOW, version: 1,
    },
  }
}
const deal = (betrieb: Betrieb, contactLabel: string) => ({
  text: contactLabel,
  item: {
    id: `deal-${betrieb}`, entityType: 'offer', number: 'O-000011', status: 'draft', offerId: 'o-1', offerNumber: 'O-000011', contactLabel,
    vehicleLabel: 'Skoda Octavia', vehicleChangedAt: null, grossPrice: '31900.00', margin: betrieb === 'nord' ? '2100.00' : null,
    documentsCount: 0, createdAt: NOW, updatedAt: NOW,
  },
})
const valuation = (betrieb: Betrieb, valuationNumber: string) => ({
  text: valuationNumber,
  item: {
    id: `valuation-${betrieb}`, valuationNumber, status: 'valid', source: 'manual', contactLabel: 'Didier Perrin', vehicleMake: 'Skoda',
    vehicleModel: 'Octavia', mileage: 61000, finalOffer: betrieb === 'nord' ? '14500.00' : null, providerValue: null, deductions: [],
    version: 1, validFrom: '2026-12-01', validUntil: '2026-12-31T22:59:59Z', usedAt: null, createdAt: NOW, updatedAt: NOW,
  },
})

const LISTS: [string, ListUnderTest][] = [
  ['Lager', {
    route: '/stock', path: '/inventory/stock-items',
    withheld: ['purchasePrice', 'notionalInputTaxAmount', 'margin', 'valuationRefAmount'],
    heading: 'stockList.columns.purchasePrice', loadError: 'stockList.loadError',
    row: { nord: car('nord', 'S-000111'), sued: car('sued', 'S-000222') },
  }],
  ['Verkauf', {
    route: '/sales', path: '/sales/deals', withheld: ['margin'],
    heading: 'salesList.columns.margin', loadError: 'salesList.loadError',
    row: { nord: deal('nord', 'Nora Nord'), sued: deal('sued', 'Susi Süd') },
  }],
  ['Bewertungen', {
    route: '/valuations', path: '/valuations', withheld: ['finalOffer', 'providerValue'],
    heading: 'valuationsList.columns.finalOffer', loadError: 'valuationsList.loadError',
    row: { nord: valuation('nord', 'B-000111'), sued: valuation('sued', 'B-000222') },
  }],
]

/** The API of one session cookie: a switch and a sign-in change who asks; every other answer follows it. */
function installApi(list: ListUnderTest, start: Betrieb) {
  const session = { betrieb: start, user: 'user-1' }
  let held: (() => void)[] | null = null
  const me = () => ({
    user: {
      id: session.user, dealershipId: 'nord', firstName: 'Test', lastName: 'Advisor', email: 'advisor@example.ch', phone: null,
      role: 'service_advisor', accessRoles: ['aftersales'], isDealerManager: false, employmentStatus: 'active', authIdentityId: 'auth-1',
      status: 'active', version: 1, createdAt: NOW, updatedAt: NOW,
    },
    activeDealership: BETRIEBE[session.betrieb],
    memberships: [BETRIEBE.nord, BETRIEBE.sued],
    entitlements: ALL_ENTITLEMENTS,
    writableCapabilities: ALL_GATED_CAPABILITIES,
    readableModules: ALL_READABLE_MODULES.map((read) => ({ ...read, withPrices: session.betrieb === 'nord' })),
    isActiveDealershipManager: false,
  })
  const schema = () => {
    const served = gridSchemas[`/v1${list.path}` as keyof typeof gridSchemas] as { fields: { field: string }[] }
    if (session.betrieb === 'nord') return served
    return {
      ...served,
      fields: served.fields.map((f) => (list.withheld.includes(f.field) ? { ...f, withheld: true, sortable: false, operators: [] } : f)),
    }
  }
  const backend = installFakeBackend([
    { method: 'GET', match: /^\/auth\/me$/, handler: me },
    {
      method: 'POST',
      match: /^\/auth\/switch-dealership$/,
      handler: (req) => {
        session.betrieb = (req.body as { dealershipId: Betrieb }).dealershipId
        return me()
      },
    },
    { method: 'POST', match: /^\/auth\/logout$/, handler: () => ({}) },
    {
      method: 'POST',
      match: /^\/auth\/login$/,
      handler: () => {
        Object.assign(session, { betrieb: 'sued', user: 'user-2' })
        return { session: me() }
      },
    },
    { method: 'GET', match: new RegExp(`^${list.path}/grid-schema$`), handler: schema },
    {
      method: 'GET',
      match: new RegExp(`^${list.path}$`),
      handler: async (req: FakeRequest) => {
        const { betrieb } = session
        if (held) await new Promise<void>((resolve) => { held?.push(resolve) })
        const sortedBy = (req.params.get('sort') ?? '').split(':')[0]
        if (betrieb === 'sued' && list.withheld.includes(sortedBy)) {
          return status(422, { error: { code: 'unprocessable_entity', message: 'x', details: { reason: 'field_withheld', field: sortedBy } } })
        }
        return { items: [list.row[betrieb].item], nextCursor: null, total: 1, totalIsEstimate: false }
      },
    },
    {
      method: 'GET',
      match: /^\/inventory\/stock-items\/figures$/,
      handler: () => ({
        vehicles: 1, stockValue: session.betrieb === 'nord' ? '20000.00' : null, prices: '27900.00', averageDaysInStock: 12, overRedDays: 0,
        margin: null, marginPercent: null,
      }),
    },
  ])
  return {
    /** What the list asked for since `from` calls ago, its views' counts (`limit=1`) left out. */
    listCalls: (from = 0) => backend.calls.slice(from).filter((c) => c.pathname === list.path && c.params.get('limit') !== '1'),
    schemaCalls: () => backend.callsTo(new RegExp(`^${list.path}/grid-schema$`)),
    callCount: () => backend.calls.length,
    /** The server is slow: the list's answers wait for `answerNow`. */
    hold: () => { held = [] },
    answerNow: () => {
      const waiting = held ?? []
      held = null
      waiting.forEach((resolve) => resolve())
    },
  }
}

function SessionControls({ back }: { back: string }) {
  const { user, activeDealership, login, switchDealership, logout, refresh } = useAuth()
  const { pathname } = useLocation()
  return (
    <div>
      <output aria-label="address">{pathname}</output>
      <output aria-label="session">{user ? `${user.id} ${activeDealership?.id}` : 'none'}</output>
      <button onClick={() => void switchDealership('nord')}>to nord</button>
      <button onClick={() => void switchDealership('sued')}>to sued</button>
      <button onClick={() => void logout()}>sign out</button>
      <button onClick={() => void refresh()}>read the session again</button>
      <button onClick={() => void login('x@example.ch', 'x')}>another signs in over it</button>
      <Link to="/elsewhere">leave</Link>
      <Link to={back}>open the list</Link>
    </div>
  )
}

/** What stood on the screen each time a session was drawn, and in the task after it: what the browser may paint, which
 * `waitFor` never sees. */
const drawn: { session: string | null; text: string | null; headings: (string | undefined)[] }[] = []
function Drawn() {
  useAuth()
  useLayoutEffect(() => {
    const note = () => {
      const session = document.querySelector('[aria-label="session"]')?.textContent ?? null
      const found = [...document.querySelectorAll('[role="columnheader"]')].map((h) => h.textContent?.trim())
      drawn.push({ session, text: document.body.textContent, headings: found })
    }
    note()
    setTimeout(note, 0)
  })
  return null
}

/** Stands in for the login screen: another user signs in and lands on the list. */
function SignIn({ to }: { to: string }) {
  const { login } = useAuth()
  const navigate = useNavigate()
  return <button onClick={() => void login('x@example.ch', 'x').then(() => navigate(to))}>sign in as another</button>
}

function open(list: ListUnderTest, route: string) {
  const queryClient = createQueryClient()
  const page = (screenOf: React.ReactNode) => <ProtectedRoute>{screenOf}</ProtectedRoute>
  renderWithProviders(
    <>
      <SessionControls back={route} />
      <Drawn />
      <Routes>
        <Route path="/login" element={<SignIn to={list.route} />} />
        <Route path="/stock" element={page(<StockListPage />)} />
        <Route path="/sales" element={page(<SalesListPage />)} />
        <Route path="/valuations" element={page(<ValuationsListPage />)} />
        <Route path="/elsewhere" element={<p>another screen</p>} />
      </Routes>
    </>,
    { route, queryClient },
  )
}

const user = userEvent.setup()
const press = (name: string) => user.click(screen.getByRole('button', { name }))
const follow = (name: string) => user.click(screen.getByRole('link', { name }))
const inSession = (text: string) => waitFor(() => expect(screen.getByLabelText('session')).toHaveTextContent(text))
const headings = () => screen.getAllByRole('columnheader').map((h) => h.textContent?.trim())
const sorts = (calls: { params: URLSearchParams }[]) => calls.map((c) => c.params.get('sort') ?? '').join()

afterEach(() => {
  cleanup()
  drawn.length = 0
  window.localStorage.clear()
  window.sessionStorage.clear()
})

describe.each(LISTS)('%s after the session changed', (_, list) => {
  const { nord, sued } = list.row

  it('reopened in a Betrieb with prices: its price column is there', async () => {
    installApi(list, 'sued')
    open(list, list.route)
    await screen.findByText(sued.text)
    expect(headings()).not.toContain(i18n.t(list.heading))
    await follow('leave')
    await press('to nord')
    await inSession('user-1 nord')

    await follow('open the list')

    await screen.findByText(nord.text)
    expect(headings()).toContain(i18n.t(list.heading))
    expect(screen.queryByText(sued.text)).not.toBeInTheDocument()
  })

  it('reopened in a Betrieb «ohne Preise»: no price column, and a sort by one is not sent', async () => {
    const api = installApi(list, 'nord')
    open(list, `${list.route}?sort=${list.withheld[0]}:desc`)
    await screen.findByText(nord.text)
    expect(headings()).toContain(i18n.t(list.heading))
    await follow('leave')
    await press('to sued')
    await inSession('user-1 sued')
    const before = api.callCount()

    await follow('open the list')

    await screen.findByText(sued.text)
    expect(headings()).not.toContain(i18n.t(list.heading))
    expect(sorts(api.listCalls(before))).not.toContain(list.withheld[0])
    expect(screen.queryByText(i18n.t(list.loadError))).not.toBeInTheDocument()
  })

  it.each([
    ['nord', 'sued'],
    ['sued', 'nord'],
  ] as const)('open during the switch from %s to %s: the first Betrieb\'s rows leave before the second answers, for good', async (from, to) => {
    const api = installApi(list, from)
    open(list, `${list.route}?sort=${list.withheld[0]}:desc`)
    await screen.findByText(list.row[from].text)
    const before = api.callCount()
    api.hold()

    await press(`to ${to}`)
    await inSession(`user-1 ${to}`)

    await waitFor(() => expect(screen.queryByText(list.row[from].text)).not.toBeInTheDocument())
    await waitFor(() => expect(api.listCalls(before)).toHaveLength(1))
    api.answerNow()
    await screen.findByText(list.row[to].text)
    expect(screen.queryByText(list.row[from].text)).not.toBeInTheDocument()
    expect(headings().includes(i18n.t(list.heading))).toBe(to === 'nord')
    // Asked once each, and only for what the second Betrieb shows.
    expect(api.schemaCalls()).toHaveLength(2)
    expect(sorts(api.listCalls(before))).toBe(to === 'nord' ? `${list.withheld[0]}:desc` : '')
  })

  it.each([
    ['the Betrieb changes', 'to sued', 'user-1 sued'],
    ['another user signs in over a live session', 'another signs in over it', 'user-2 sued'],
  ])('%s: the new session is never drawn with a row or a price column of the one before', async (_, button, session) => {
    installApi(list, 'nord')
    open(list, list.route)
    await screen.findByText(nord.text)
    await waitFor(() => expect(headings()).toContain(i18n.t(list.heading)))

    await press(button)
    await screen.findByText(sued.text)

    const under = drawn.filter((each) => each.session === session)
    expect(under.length).toBeGreaterThan(0)
    expect(under.filter((each) => each.text?.includes(nord.text))).toEqual([])
    expect(under.filter((each) => each.headings.includes(i18n.t(list.heading)))).toEqual([])
  })

  it('another user signs in after a sign-out, on a slow server: not one row of the first', async () => {
    const api = installApi(list, 'nord')
    open(list, list.route)
    await screen.findByText(nord.text)
    api.hold()

    await press('sign out')
    await inSession('none')
    expect(screen.queryByText(nord.text)).not.toBeInTheDocument()
    await press('sign in as another')
    await inSession('user-2 sued')
    await waitFor(() => expect(screen.getByLabelText('address')).toHaveTextContent(list.route))
    expect(screen.queryByText(nord.text)).not.toBeInTheDocument()

    await waitFor(() => expect(api.schemaCalls()).toHaveLength(2))
    expect(screen.queryByText(nord.text)).not.toBeInTheDocument()
    api.answerNow()
    await screen.findByText(sued.text)
    expect(screen.queryByText(nord.text)).not.toBeInTheDocument()
    expect(headings()).not.toContain(i18n.t(list.heading))
  })
})

it('an answer still on its way from the first Betrieb during the switch is never shown', async () => {
  const [, list] = LISTS[0]
  const api = installApi(list, 'nord')
  api.hold()
  open(list, list.route)
  await waitFor(() => expect(api.listCalls()).toHaveLength(1))

  await press('to sued')
  await inSession('user-1 sued')
  await waitFor(() => expect(api.listCalls()).toHaveLength(2))
  api.answerNow()

  await screen.findByText(list.row.sued.text)
  await new Promise((resolve) => setTimeout(resolve, 50))
  expect(screen.queryByText(list.row.nord.text)).not.toBeInTheDocument()
})

it('a session read again for the same person in the same Betrieb keeps what is loaded', async () => {
  const [, list] = LISTS[0]
  const api = installApi(list, 'nord')
  open(list, list.route)
  await screen.findByText(list.row.nord.text)
  await waitFor(() => expect(api.listCalls()).toHaveLength(1))

  await press('read the session again')
  await new Promise((resolve) => setTimeout(resolve, 50))

  expect(screen.getByText(list.row.nord.text)).toBeInTheDocument()
  expect(api.listCalls()).toHaveLength(1)
  expect(api.schemaCalls()).toHaveLength(1)
})
