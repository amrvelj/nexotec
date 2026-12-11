// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, within } from '@testing-library/react'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, type FakeRoute } from '../../../../test/fakeBackend'
import type { ServiceOrderPositionRead, ServiceOrderRead } from '../../../../api/types'
import { ServiceOrderDetailPage } from '../../pages/ServiceOrderDetailPage'
import { HISTORY, JOB_ID, LABOUR_BY_TIME, ORDER_ID, order } from '../../test/serviceOrderFixtures'

// KAN-964 PR-4 (slice 2, section 3.3): an article line on the order's positions — its kind, its
// number, its quantity in its unit and its price, as the server sends them. The line dialog
// «Artikel» (D13) comes with PR-5; until then the line is shown and can be deleted.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)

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

const OIL: ServiceOrderPositionRead = {
  id: 'pos-oil',
  jobId: JOB_ID,
  sortIndex: 3,
  kind: 'article',
  state: 'open',
  text: 'Motorenöl 5W-30',
  labourCategoryId: null,
  labourCategoryLabel: null,
  time: null,
  unitPrice: { amount: '24.0000', entered: 'net', vatRate: '8.10', net: '24.0000', gross: '25.9440' },
  lineNet: '108.00',
  lineGross: '116.75',
  rateSource: null,
  labourRateId: null,
  rateValidFrom: null,
  pricedAt: '2026-11-26T08:12:00Z',
  pricedBy: 'user-1',
  pricedByLabel: 'Sandra Keller',
  checkNeeded: false,
  article: { articleId: 'article-1', number: 'OEL-5W30', name: 'Motorenöl 5W-30', unit: 'l', inHouse: true },
  quantity: '4.500',
  priceSource: 'list',
  cost: { unitCost: '8.0000', lineCost: '36.00', missing: false },
}

function renderOrder(current: ServiceOrderRead) {
  installFakeBackend([
    me,
    { method: 'GET', match: new RegExp(`^/service-orders/${ORDER_ID}$`), handler: () => current },
    { method: 'GET', match: /\/history$/, handler: () => HISTORY },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
    </Routes>,
    { route: `/aftersales/orders/${ORDER_ID}` },
  )
}

describe('an article line on the order (KAN-964 PR-4)', () => {
  it('shows its kind, number, quantity in its unit and its price', async () => {
    const base = order()
    renderOrder(order({ jobs: [{ ...base.jobs[0], positions: [LABOUR_BY_TIME, OIL], answers: [] }] }))

    const row = await screen.findByTestId(`position-${OIL.id}`)
    expect(within(row).getByText(t('serviceOrder.kind.article'))).toBeInTheDocument()
    expect(within(row).getByText(t('serviceOrder.kindDetail.article', { number: 'OEL-5W30' }))).toBeInTheDocument()
    expect(within(row).getByText(/^4\.5 l$/)).toBeInTheDocument()
    expect(within(row).getByText(/108\.00/)).toBeInTheDocument()
  })
})
