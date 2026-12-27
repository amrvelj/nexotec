// @vitest-environment jsdom
import { expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen } from '@testing-library/react'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { HISTORY, ORDER_ID, order } from '../test/serviceOrderFixtures'
import { ServiceOrderDetailPage } from './ServiceOrderDetailPage'

it("KAN-1668, criterion 10: the order's header counts the ordering party's other orders", async () => {
  const shown = order()
  const { contactId, label } = shown.contact
  const backend = installFakeBackend([
    { method: 'GET', match: new RegExp(`^/service-orders/${ORDER_ID}$`), handler: () => shown },
    { method: 'GET', match: /\/history$/, handler: () => HISTORY },
    { method: 'GET', match: /^\/service-orders\/contact-counts$/, handler: () => [{ contactId, open: 1, done: 14 }] },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
    </Routes>,
    { route: `/aftersales/orders/${ORDER_ID}` },
  )
  const line = await screen.findByTestId('contact-orders')
  expect(line.textContent).toBe(`Weitere Werkstattaufträge von ${label}: 1 offen · 14 erledigt`)
  // In the header's own card, beside the order's name.
  expect(line.closest('[data-record-header]')?.querySelector('h1')).toBeTruthy()
  const [call] = backend.callsTo(/^\/service-orders\/contact-counts$/, 'GET')
  expect([call.params.getAll('contactId'), call.params.get('exceptOrderId')]).toEqual([[contactId], shown.id])
})
