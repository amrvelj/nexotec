// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, type FakeRoute } from '../../../../test/fakeBackend'
import type { ServiceOrderJobAnswerRead, ServiceOrderPositionRead, ServiceOrderRead } from '../../../../api/types'
import { ServiceOrderDetailPage } from '../../pages/ServiceOrderDetailPage'
import { HISTORY, JOB_ID, LABOUR_BY_TIME, LABOUR_FIXED_NO_TIME, ORDER_ID, TEXT_POSITION, order } from '../../test/serviceOrderFixtures'

// KAN-1254: each kind of position has its own icon — labour (by time or fixed) the wrench, an
// article the cog, a text the page — the same in «Positionen» and in the answered lines.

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

const FIXED: ServiceOrderPositionRead = { ...LABOUR_FIXED_NO_TIME, id: 'pos-fixed', sortIndex: 2 }

const OIL: ServiceOrderPositionRead = {
  ...LABOUR_BY_TIME,
  id: 'pos-oil',
  sortIndex: 3,
  kind: 'article',
  text: 'Motorenöl 5W-30',
  labourCategoryId: null,
  labourCategoryLabel: null,
  time: null,
  unitPrice: { amount: '24.0000', entered: 'net', vatRate: '8.10', net: '24.0000', gross: '25.9440' },
  lineNet: '108.00',
  lineGross: '116.75',
  rateSource: null,
  labourRateId: null,
  article: { articleId: 'article-1', number: 'OEL-5W30', name: 'Motorenöl 5W-30', unit: 'l', inHouse: true },
  quantity: '4.500',
  priceSource: 'list',
  cost: { unitCost: '8.0000', lineCost: '36.00', missing: false },
}

const line = (id: string, position: ServiceOrderPositionRead, quantity: string | null) => ({
  id, positionId: position.id, kind: position.kind, text: position.text, quantity, timeUnit: null, workUnitsPerHour: null,
  unitPrice: null, lineNet: null, lineGross: null, unit: position.kind === 'article' ? 'l' : null,
})

const ANSWERED = [
  line('line-1', LABOUR_BY_TIME, '6.00'),
  line('line-2', OIL, '4.500'),
  line('line-3', TEXT_POSITION, null),
] as NonNullable<ServiceOrderJobAnswerRead['lines']>

function current(): ServiceOrderRead {
  const job = order().jobs[0]
  return order({
    jobs: [{
      ...job,
      positions: [LABOUR_BY_TIME, FIXED, OIL, TEXT_POSITION],
      answers: (job.answers ?? []).map((answer) => ({ ...answer, lines: ANSWERED })),
    }],
  })
}

function renderOrder() {
  installFakeBackend([
    me,
    { method: 'GET', match: new RegExp(`^/service-orders/${ORDER_ID}$`), handler: () => current() },
    { method: 'GET', match: /\/history$/, handler: () => HISTORY },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
    </Routes>,
    { route: `/aftersales/orders/${ORDER_ID}` },
  )
}

const icon = (row: HTMLElement) => within(row).getByTestId('position-kind-icon').getAttribute('data-icon')

describe('the icon of a position\'s kind (KAN-1254)', () => {
  it('«Positionen»: labour the wrench, an article the cog, a text the page', async () => {
    renderOrder()

    expect(icon(await screen.findByTestId(`position-${LABOUR_BY_TIME.id}`))).toBe('labour')
    expect(icon(screen.getByTestId(`position-${FIXED.id}`))).toBe('labour')
    expect(icon(screen.getByTestId(`position-${OIL.id}`))).toBe('article')
    expect(icon(screen.getByTestId(`position-${TEXT_POSITION.id}`))).toBe('text')
  })

  it('the answered lines show the same icon per kind', async () => {
    const user = userEvent.setup()
    renderOrder()

    const block = await screen.findByTestId(`answered-lines-${JOB_ID}`)
    await user.click(within(block).getByRole('button', { name: /^Wie beantwortet: Angenommen/ }))
    const table = await screen.findByTestId(`answered-lines-table-${JOB_ID}`)
    const icons = within(table).getAllByTestId('position-kind-icon').map((node) => node.getAttribute('data-icon'))
    expect(icons).toEqual(['labour', 'article', 'text'])
  })
})
