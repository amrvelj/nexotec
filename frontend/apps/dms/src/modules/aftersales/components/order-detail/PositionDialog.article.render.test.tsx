// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeRoute } from '../../../../test/fakeBackend'
import { beginningsLost, keyByKey } from '../../../../test/keyByKey'
import type { OrderArticleRead, ServiceOrderPositionRead, ServiceOrderRead } from '../../../../api/types'
import { ServiceOrderDetailPage } from '../../pages/ServiceOrderDetailPage'
import { PositionDialog } from './PositionDialog'
import { HISTORY, JOB_ID, LABOUR_BY_TIME, ORDER_ID, order } from '../../test/serviceOrderFixtures'

// KAN-964 PR-5 (slice 2, section 3.3; AS2-02 criteria 2 and 3): D13 «Position», kind «Artikel» —
// the search, what the dialog says of the article (decisions 122, 184), the quantity in its unit,
// the price proposed with its source (decision 105, ruling 18) or typed net or gross; and D17
// «Teile», the order's article lines. Check 153: the purchase price and the cost show only where
// the server sent them.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const POSITIONS = new RegExp(`^/service-orders/${ORDER_ID}/jobs/${JOB_ID}/positions$`)
const ARTICLES = new RegExp(`^/service-orders/${ORDER_ID}/articles`)

function article(overrides: Partial<OrderArticleRead> = {}): OrderArticleRead {
  return {
    articleId: 'article-oil',
    number: 'OEL-5W30',
    name: 'Motorenöl 5W-30',
    unit: 'l',
    unitTakesDecimals: true,
    articleGroupName: 'Öle',
    mayAddWithoutAsking: true,
    inHouse: true,
    keptOnShelf: false,
    isUnchecked: false,
    proposal: { amount: '24.0000', entered: 'net', source: 'list' },
    purchasePrice: null,
    ...overrides,
  }
}

const OIL_LINE: ServiceOrderPositionRead = {
  ...LABOUR_BY_TIME,
  id: 'pos-oil',
  kind: 'article',
  text: 'Motorenöl 5W-30',
  labourCategoryId: null,
  labourCategoryLabel: null,
  time: null,
  checkNeeded: false,
  unitPrice: { amount: '24.0000', entered: 'net', vatRate: '8.10', net: '24.0000', gross: '25.9440' },
  lineNet: '108.00',
  lineGross: '116.75',
  rateSource: null,
  labourRateId: null,
  rateValidFrom: null,
  article: { articleId: 'article-oil', number: 'OEL-5W30', name: 'Motorenöl 5W-30', unit: 'l', inHouse: true },
  quantity: '4.500',
  priceSource: 'list',
  cost: null,
}

function install(hits: OrderArticleRead[]) {
  return installFakeBackend([
    { method: 'GET', match: /^\/dealerships\/dealership-1$/, handler: () => ({ id: 'dealership-1', vatRate: '8.10' }) },
    { method: 'GET', match: ARTICLES, handler: () => hits },
    { method: 'POST', match: POSITIONS, handler: () => order() },
    { method: 'PATCH', match: /\/positions\/pos-oil$/, handler: () => order() },
  ])
}

const field = (label: string) => screen.getByRole('textbox', { name: (name) => name.startsWith(label) })

function renderDialog(position: ServiceOrderPositionRead | null = null) {
  const onSaved = vi.fn()
  renderWithProviders(
    <PositionDialog opened order={{ id: ORDER_ID, version: 3 }} jobId={JOB_ID} position={position} onClose={() => {}} onSaved={onSaved} onReload={() => {}} />,
  )
  return { onSaved }
}

async function findAndChoose(user: ReturnType<typeof userEvent.setup>, name = 'Motorenöl 5W-30') {
  await user.click(screen.getByRole('radio', { name: t('serviceOrder.positionDialog.kinds.article') }))
  await user.type(field(t('serviceOrder.articleDialog.search')), 'oel')
  const hits = await screen.findByTestId('article-hits')
  await user.click(within(hits).getByText(name))
}

describe('D13 «Artikel» (KAN-964 PR-5)', () => {
  it('finds the article, says its group and marks, proposes its price with the source; left as proposed, no price is sent', async () => {
    const user = userEvent.setup()
    const backend = install([article()])
    const { onSaved } = renderDialog()

    await findAndChoose(user)

    const chosen = screen.getByTestId('article-chosen')
    expect(within(chosen).getByText('Öle')).toBeInTheDocument()
    expect(within(chosen).getByText(t('serviceOrder.articleDialog.withoutAsking'))).toBeInTheDocument()
    expect(within(chosen).getByText(t('serviceOrder.articleDialog.inHouse'))).toBeInTheDocument()
    expect(screen.getByTestId('article-price-source')).toHaveTextContent(
      t('serviceOrder.articleDialog.proposal', {
        source: t('serviceOrder.articlePriceSource.list'),
        entered: t('serviceOrder.articleDialog.entered.net'),
      }),
    )
    expect(field(t('serviceOrder.articleDialog.priceNet'))).toHaveValue('CHF 24.00')
    expect(field(t('serviceOrder.articleDialog.priceGross'))).toHaveValue('CHF 25.94')
    expect(field(t('serviceOrder.positionDialog.text'))).toHaveValue('Motorenöl 5W-30')
    expect(field(t('serviceOrder.articleDialog.unit'))).toHaveValue('l')

    const quantity = field(t('serviceOrder.positionDialog.quantity'))
    await user.clear(quantity)
    await user.type(quantity, '4.5')
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))

    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    const [post] = backend.callsTo(POSITIONS, 'POST')
    expect(post.body).toEqual({ kind: 'article', text: 'Motorenöl 5W-30', articleId: 'article-oil', quantity: '4.5' })
    expect(post.headers.get('If-Match')).toBe('3')
    expect(post.headers.get('Idempotency-Key')).toBeTruthy()
  })

  it('a typed gross price leads: it is sent as the price, entered gross', async () => {
    const user = userEvent.setup()
    const backend = install([article()])
    const { onSaved } = renderDialog()

    await findAndChoose(user)
    const gross = field(t('serviceOrder.articleDialog.priceGross'))
    await user.clear(gross)
    await user.type(gross, '30')
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))

    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    const [post] = backend.callsTo(POSITIONS, 'POST')
    expect(post.body).toMatchObject({ kind: 'article', articleId: 'article-oil', unitPrice: '30', priceEntered: 'gross' })
  })

  it('without a proposal the price is asked for, and nothing is sent', async () => {
    const user = userEvent.setup()
    const backend = install([article({ proposal: null, mayAddWithoutAsking: false, inHouse: false, isUnchecked: true })])
    renderDialog()

    await findAndChoose(user)
    expect(screen.getByTestId('article-price-source')).toHaveTextContent(t('serviceOrder.articleDialog.noProposal'))
    expect(within(screen.getByTestId('article-chosen')).getByText(t('serviceOrder.articleDialog.unchecked'))).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))

    expect(await screen.findByText(t('serviceOrder.positionDialog.missing.price'))).toBeInTheDocument()
    expect(backend.callsTo(POSITIONS, 'POST')).toHaveLength(0)
  })

  it('a submit with no article chosen says so and sends nothing', async () => {
    const user = userEvent.setup()
    const backend = install([article()])
    renderDialog()

    await user.click(screen.getByRole('radio', { name: t('serviceOrder.positionDialog.kinds.article') }))
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))

    expect(await screen.findByText(t('serviceOrder.positionDialog.missing.article'))).toBeInTheDocument()
    expect(backend.callsTo(POSITIONS, 'POST')).toHaveLength(0)
  })

  it('check 153: the purchase price shows only when the server sends it', async () => {
    const user = userEvent.setup()
    install([article({ purchasePrice: '8.0000' })])
    renderDialog()

    await findAndChoose(user)
    expect(screen.getByTestId('article-purchase-price')).toHaveTextContent(
      t('serviceOrder.articleDialog.purchasePrice', { amount: "CHF 8.00" }),
    )
  })

  it('check 153: without the right, no purchase price is shown', async () => {
    const user = userEvent.setup()
    install([article({ purchasePrice: null })])
    renderDialog()

    await findAndChoose(user)
    expect(screen.queryByTestId('article-purchase-price')).not.toBeInTheDocument()
  })

  it('an article line is changed in the same dialog: a new quantity is sent alone', async () => {
    const user = userEvent.setup()
    const backend = install([])
    const { onSaved } = renderDialog(OIL_LINE)

    expect(screen.queryByRole('radio', { name: t('serviceOrder.positionDialog.kinds.article') })).not.toBeInTheDocument()
    expect(field(t('serviceOrder.articleDialog.number'))).toHaveValue('OEL-5W30')
    expect(screen.getByTestId('article-price-source')).toHaveTextContent(
      t('serviceOrder.articleDialog.source', { source: t('serviceOrder.articlePriceSource.list') }),
    )
    const quantity = field(t('serviceOrder.positionDialog.quantity'))
    await user.clear(quantity)
    await user.type(quantity, '6')
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))

    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    const [patch] = backend.callsTo(/\/positions\/pos-oil$/, 'PATCH')
    expect(patch.body).toEqual({ quantity: '6' })
    expect(patch.headers.get('If-Match')).toBe('3')
  })

  it('KAN-1652: quantity and prices are typed key by key; a lone «-» is no figure and nothing is sent', async () => {
    const user = userEvent.setup()
    const backend = install([article()])
    renderDialog()
    await findAndChoose(user)
    const quantity = field(t('serviceOrder.positionDialog.quantity'))
    expect(await beginningsLost(user, quantity)).toEqual([])
    expect(await beginningsLost(user, field(t('serviceOrder.articleDialog.priceNet')), { prefix: 'CHF ' })).toEqual([])
    expect(field(t('serviceOrder.articleDialog.priceGross'))).toHaveValue('')
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))
    expect(await screen.findByText(t('serviceOrder.positionDialog.missing.quantity'))).toBeInTheDocument()
    expect(screen.getByText(t('serviceOrder.positionDialog.missing.price'))).toBeInTheDocument()

    await keyByKey(user, quantity, '0,5')
    await keyByKey(user, field(t('serviceOrder.articleDialog.priceGross')), '0.5')
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))
    await waitFor(() => expect(backend.callsTo(POSITIONS, 'POST')).toHaveLength(1))
    expect(backend.callsTo(POSITIONS, 'POST')[0].body).toMatchObject({ quantity: '0.5', unitPrice: '0.5', priceEntered: 'gross' })
  })

  it('KAN-1652: a unit without decimals refuses «0.5» instead of making it 5', async () => {
    const user = userEvent.setup()
    const backend = install([article({ unit: 'Stk', unitTakesDecimals: false })])
    renderDialog()
    await findAndChoose(user)
    const quantity = field(t('serviceOrder.positionDialog.quantity'))
    expect(await keyByKey(user, quantity, '0.5')).toEqual(['0', '0.', '0.5'])
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))
    expect(await screen.findByText(t('common.wholeNumber'))).toBeInTheDocument()
    expect(backend.callsTo(POSITIONS, 'POST')).toHaveLength(0)
  })
})

const me: FakeRoute = {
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
}

function renderPartsTab(current: ServiceOrderRead) {
  installFakeBackend([
    me,
    { method: 'GET', match: new RegExp(`^/service-orders/${ORDER_ID}$`), handler: () => current },
    { method: 'GET', match: /\/history$/, handler: () => HISTORY },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
    </Routes>,
    { route: `/aftersales/orders/${ORDER_ID}?tab=parts` },
  )
}

describe('D17 «Teile» (KAN-964 PR-5)', () => {
  it('lists the article lines with number, quantity in the unit, price and its source; no cost without the right', async () => {
    const base = order()
    renderPartsTab(order({ jobs: [{ ...base.jobs[0], positions: [LABOUR_BY_TIME, OIL_LINE], answers: [] }] }))

    const row = await screen.findByTestId(`part-${OIL_LINE.id}`)
    expect(within(row).getByText('OEL-5W30')).toBeInTheDocument()
    expect(within(row).getByText(/^4\.5 l$/)).toBeInTheDocument()
    expect(within(row).getByText(/108\.00/)).toBeInTheDocument()
    expect(within(row).getByText(t('serviceOrder.articlePriceSource.list'))).toBeInTheDocument()
    expect(within(row).getByText(t('serviceOrder.articleDialog.inHouse'))).toBeInTheDocument()
    // Only the article line: the labour line is not a part.
    expect(screen.queryByTestId(`part-${LABOUR_BY_TIME.id}`)).not.toBeInTheDocument()
    // Check 153: the server sent no cost, so there is no cost column.
    expect(screen.queryByText(t('serviceOrder.parts.columns.cost'))).not.toBeInTheDocument()
  })

  it('check 153: the cost shows where the server sent it, «Einstand fehlt» when none was kept', async () => {
    const base = order()
    const withCost = { ...OIL_LINE, cost: { unitCost: '0.0000', lineCost: '0.00', missing: true } }
    renderPartsTab(order({ jobs: [{ ...base.jobs[0], positions: [withCost], answers: [] }] }))

    const cell = await screen.findByTestId(`part-cost-${OIL_LINE.id}`)
    expect(cell).toHaveTextContent(t('serviceOrder.parts.costMissing'))
    expect(screen.getByText(t('serviceOrder.parts.columns.cost'))).toBeInTheDocument()
  })

  it('an order without articles says so', async () => {
    renderPartsTab(order())
    expect(await screen.findByTestId('parts-empty')).toHaveTextContent(t('serviceOrder.parts.empty'))
  })
})

describe('check 152 on D17 (KAN-964 PR-5)', () => {
  it('check 152: the technician, refused the order, sees no price on «Teile»', async () => {
    const technician: FakeRoute = {
      ...me,
      handler: () => {
        const session = (me.handler as () => { user: Record<string, unknown> } & Record<string, unknown>)()
        return { ...session, user: { ...session.user, role: 'technician', accessRoles: ['technician'] }, writableCapabilities: [] }
      },
    }
    installFakeBackend([
      technician,
      { method: 'GET', match: new RegExp(`^/service-orders/${ORDER_ID}$`), handler: () => status(403, { error: { code: 'forbidden', message: 'no' } }) },
    ])
    renderWithProviders(
      <Routes>
        <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
      </Routes>,
      { route: `/aftersales/orders/${ORDER_ID}?tab=parts` },
    )
    // KAN-1238: a 403 is titled with the role's sentence, not a failed load.
    expect((await screen.findAllByText(t('serviceOrders.forbidden'))).length).toBeGreaterThan(0)
    expect(screen.queryByText(/CHF/)).toBeNull()
    expect(screen.queryByTestId('parts-table')).toBeNull()
  })
})
