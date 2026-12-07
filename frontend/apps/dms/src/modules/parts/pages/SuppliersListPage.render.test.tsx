// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes, useParams } from 'react-router-dom'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { SuppliersListPage } from './SuppliersListPage'
import { DEALERSHIP } from '../test/articleFixtures'

// KAN-963 (T14): the suppliers — the group's company contacts with the role «supplier» (ruling 199),
// our customer number there and «order by», page by page.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const SUPPLIERS = new RegExp(`^/dealerships/${DEALERSHIP}/parts/suppliers$`)

const supplier = (over: Record<string, unknown> = {}) => ({
  contactId: 'contact-9',
  name: 'Teile Muster AG',
  isSupplier: true,
  accountNumber: '104482',
  shopUrl: null,
  orderEmail: null,
  deliveryTimes: null,
  orderCutoff: 'Bis 11:00 für die Tour 14:00',
  returnDays: null,
  oldPartsReturnDays: null,
  version: 1,
  ...over,
})

function SupplierStandIn() {
  return <p>supplier page {useParams().contactId}</p>
}

function renderList() {
  renderWithProviders(
    <Routes>
      <Route path="/parts/suppliers" element={<SuppliersListPage />} />
      <Route path="/parts/suppliers/:contactId" element={<SupplierStandIn />} />
    </Routes>,
    { route: '/parts/suppliers' },
  )
}

describe('the suppliers (KAN-963, T14)', () => {
  it('lists each supplier with our customer number and «order by», and opens him', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      {
        method: 'GET',
        match: SUPPLIERS,
        handler: () => ({
          items: [supplier(), supplier({ contactId: 'contact-8', name: 'Beispiel Autoteile AG', accountNumber: null, orderCutoff: null })],
          nextCursor: null,
          total: 2,
          totalIsEstimate: false,
        }),
      },
    ])
    renderList()
    expect(await screen.findByText('Teile Muster AG')).toBeTruthy()
    expect(screen.getByText(t('parts.supplier.accountNumberInline', { number: '104482' }))).toBeTruthy()
    expect(screen.getByText(t('parts.supplier.orderCutoffInline', { cutoff: 'Bis 11:00 für die Tour 14:00' }))).toBeTruthy()
    expect(screen.getByText(t('parts.suppliers.note'))).toBeTruthy()
    // A supplier without a number or «order by» shows neither line.
    expect(screen.getAllByText(/Unsere Kundennummer/)).toHaveLength(1)
    await user.click(screen.getByText('Beispiel Autoteile AG'))
    expect(await screen.findByText('supplier page contact-8')).toBeTruthy()
  })

  it('reads the next page with the cursor the server gave', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([
      {
        method: 'GET',
        match: SUPPLIERS,
        handler: (request: { params: URLSearchParams }) =>
          request.params.get('cursor') === 'c-2'
            ? { items: [supplier({ contactId: 'contact-8', name: 'Zweite Teile GmbH' })], nextCursor: null, total: 2, totalIsEstimate: false }
            : { items: [supplier()], nextCursor: 'c-2', total: 2, totalIsEstimate: false },
      },
    ])
    renderList()
    await screen.findByText('Teile Muster AG')
    await user.click(screen.getByRole('button', { name: t('parts.suppliers.more') }))
    expect(await screen.findByText('Zweite Teile GmbH')).toBeTruthy()
    await waitFor(() => expect(backend.callsTo(SUPPLIERS, 'GET').map((call) => call.params.get('cursor'))).toEqual([null, 'c-2']))
    expect(screen.queryByRole('button', { name: t('parts.suppliers.more') })).toBeNull()
  })

  it('says when no contact holds the role', async () => {
    installFakeBackend([{ method: 'GET', match: SUPPLIERS, handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }) }])
    renderList()
    expect(await screen.findByText(t('parts.suppliers.none'))).toBeTruthy()
  })
})
