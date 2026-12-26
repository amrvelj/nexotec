import { Route, Routes } from 'react-router-dom'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, type FakeRoute } from '../../../test/fakeBackend'
import type { BillingRead, ServiceOrderRead } from '../../../api/types'
import { ServiceOrderClosingPage } from '../pages/ServiceOrderClosingPage'
import { ServiceOrderDetailPage } from '../pages/ServiceOrderDetailPage'
import { BILLING_PATH, doneOrder, me, ORDER_PATH } from './closingPage'
import { HISTORY, ORDER_ID } from './serviceOrderFixtures'

/** The page, its reads answered by `current`; a write of a test's own (`extra`) may change it. */
export function renderPage(current: BillingRead | (() => BillingRead), extra: FakeRoute[] = [], shown: ServiceOrderRead | (() => ServiceOrderRead) = doneOrder(), canWrite = true) {
  const backend = installFakeBackend([
    ...extra,
    canWrite ? me : { ...me, handler: () => ({ ...(me.handler as () => object)(), writableCapabilities: [] }) },
    { method: 'GET', match: BILLING_PATH, handler: () => (typeof current === 'function' ? current() : current) },
    { method: 'GET', match: ORDER_PATH, handler: () => (typeof shown === 'function' ? shown() : shown) },
    { method: 'GET', match: /\/clocks$/, handler: () => [] },
    { method: 'GET', match: /\/history$/, handler: () => HISTORY },
  ])
  const { queryClient } = renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
      <Route path="/aftersales/orders/:id/closing" element={<ServiceOrderClosingPage />} />
    </Routes>,
    { route: `/aftersales/orders/${ORDER_ID}/closing` },
  )
  return Object.assign(backend, { queryClient })
}
