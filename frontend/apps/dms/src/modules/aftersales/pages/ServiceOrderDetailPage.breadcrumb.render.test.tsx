// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor } from '@testing-library/react'
import { BreadcrumbProvider, type BreadcrumbSegment } from '@nexotec/ui-kit'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import { HISTORY, ORDER_ID, order } from '../test/serviceOrderFixtures'
import { ServiceOrderDetailPage } from './ServiceOrderDetailPage'

// KAN-1251: the order's breadcrumb never shows the route's id — a neutral «Auftrag» while the
// order loads, is refused or is not found; its number once loaded.
// KAN-1238: a refused role reads the list's sentence as the page's title; any other failure keeps
// «Der Auftrag konnte nicht geladen werden.».

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const UUID_LIKE = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i
const RAW_ID = '01a290ef-1551-703a-b410-033015b80ff2'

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

function renderOrder(id: string, answer: () => unknown) {
  installFakeBackend([
    me,
    { method: 'GET', match: new RegExp(`^/service-orders/${id}$`), handler: answer },
    { method: 'GET', match: /\/history$/, handler: () => HISTORY },
  ])
  const calls: string[][] = []
  renderWithProviders(
    <BreadcrumbProvider value={(segments: BreadcrumbSegment[]) => calls.push(segments.map((s) => (typeof s === 'string' ? s : s.label)))}>
      <Routes>
        <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
      </Routes>
    </BreadcrumbProvider>,
    { route: `/aftersales/orders/${id}` },
  )
  return calls
}

const neverIds = (calls: string[][]) => expect(calls.flat().some((segment) => UUID_LIKE.test(segment))).toBe(false)

describe('the order\'s breadcrumb and refusal (KAN-1251, KAN-1238)', () => {
  it('while the order loads: «Auftrag», never the id', async () => {
    const calls = renderOrder(RAW_ID, () => new Promise(() => {}))

    await waitFor(() => expect(calls.at(-1)).toEqual([t('shell.nav.orders'), t('serviceOrder.breadcrumbFallback')]))
    neverIds(calls)
  })

  it('refused for the role: «Auftrag» in the breadcrumb, the list\'s sentence as the title, the reason below', async () => {
    const calls = renderOrder(RAW_ID, () => status(403, { error: { code: 'forbidden', message: 'Your role may not do this.' } }))

    expect(await screen.findByText(t('serviceOrders.forbidden'))).toBeInTheDocument()
    expect(screen.queryByText(t('serviceOrder.loadError'))).not.toBeInTheDocument()
    expect(calls.at(-1)).toEqual([t('shell.nav.orders'), t('serviceOrder.breadcrumbFallback')])
    neverIds(calls)
  })

  it('not found: «Auftrag» in the breadcrumb, the failed-load title', async () => {
    const calls = renderOrder(RAW_ID, () => status(404, { error: { code: 'not_found', message: 'Not found.' } }))

    expect(await screen.findByText(t('serviceOrder.loadError'))).toBeInTheDocument()
    expect(screen.queryByText(t('serviceOrders.forbidden'))).not.toBeInTheDocument()
    expect(calls.at(-1)).toEqual([t('shell.nav.orders'), t('serviceOrder.breadcrumbFallback')])
    neverIds(calls)
  })

  it('loaded: the order number', async () => {
    const loaded = order()
    const calls = renderOrder(ORDER_ID, () => loaded)

    await waitFor(() => expect(calls.at(-1)).toEqual([t('shell.nav.orders'), loaded.orderNumber]))
  })

  it.each(['de', 'fr', 'it', 'en'])('«%s» has both texts', async (lng) => {
    await i18n.loadLanguages(lng)
    const fixed = i18n.getFixedT(lng)
    for (const key of ['serviceOrder.breadcrumbFallback', 'serviceOrders.forbidden']) {
      expect(i18n.exists(key, { lng }), `${lng}:${key}`).toBe(true)
      expect(fixed(key)).not.toBe(key)
    }
  })
})
