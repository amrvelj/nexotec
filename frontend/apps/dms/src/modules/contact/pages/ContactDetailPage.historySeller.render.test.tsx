// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { contact } from '../../../test/fixtures'
import { ContactDetailPage } from './ContactDetailPage'

// KAN-1584 (Anto, 24.12.2026): the tab «Verlauf» of a contact is for everybody who may open the
// contact. A seller, who holds no other role and may write no user, sees who changed what and when.

const SELLER = {
  user: { id: 'user-1', firstName: 'Sina', lastName: 'Seller', email: 'sina@example.ch', accessRoles: ['sales'], isDealerManager: false },
  activeDealership: { id: 'd-1', legalName: 'Garage Nord AG' },
  memberships: [{ id: 'd-1', legalName: 'Garage Nord AG' }],
  entitlements: ['sales'],
  writableCapabilities: ['contacts', 'sales_offers', 'sales_contracts'],
}

describe('contact detail — «Verlauf» for a seller (KAN-1584)', () => {
  it('shows the entries with the change, the person and the day', async () => {
    const backend = installFakeBackend([
      { match: /\/auth\/me$/, handler: () => SELLER },
      { match: /^\/contacts\/c1\/phones$/, handler: () => ({ items: [] }) },
      { match: /^\/contacts\/c1\/emails$/, handler: () => ({ items: [] }) },
      { match: /^\/contacts\/c1\/vehicles$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/contacts\/c1\/external-ids$/, handler: () => ({ items: [], nextCursor: null }) },
      {
        match: /^\/contacts\/c1\/audit-log$/,
        handler: () => ({
          items: [
            {
              id: 'ev-1', entityType: 'contact', entityId: 'c1', tenantId: 'group-1', action: 'update', actorId: 'user-2',
              before: { address_locality: 'Uster' }, after: { address_locality: 'Wetzikon' }, reason: null,
              createdAt: '2026-10-01T10:00:00Z',
            },
          ],
          nextCursor: null,
          labels: { 'user-2': 'Anna Muster' },
        }),
      },
      { match: /^\/contacts\/c1$/, handler: () => contact({ id: 'c1' }) },
    ])
    renderWithProviders(
      <Routes>
        <Route path="/contacts/:id" element={<ContactDetailPage />} />
      </Routes>,
      { route: '/contacts/c1' },
    )

    const user = userEvent.setup()
    // The number of entries follows the tab's name.
    await user.click(await screen.findByRole('tab', { name: new RegExp(`^${i18n.t('contactDetail.tabs.history')}`) }))

    expect(await screen.findByText(/Uster → Wetzikon/)).toBeInTheDocument()
    expect(screen.getByText(/Anna Muster/)).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('contactDetail.errors.failedToLoadHistory'))).not.toBeInTheDocument()
    expect(screen.queryByText(i18n.t('apiRefusal.forbidden'))).not.toBeInTheDocument()
    expect(backend.callsTo(/\/audit-log$/, 'GET')).toHaveLength(1)
  })
})
