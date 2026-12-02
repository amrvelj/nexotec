// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { screen } from '@testing-library/react'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_GATED_CAPABILITIES, installFakeBackend, type FakeRoute } from '../../../test/fakeBackend'
import { SalesListPage } from './SalesListPage'

// KAN-884 (ADR-104, KAN-430): «Neue Offerte» — in the Sales list's header and its
// empty state — is offered only to a role that may write offers; the server's 403
// stays the authority.

const session = (writableCapabilities: string[]): FakeRoute => ({
  method: 'GET',
  match: /\/auth\/me$/,
  handler: () => ({
    user: { id: 'user-1', firstName: 'Test', lastName: 'User', email: 'test@example.ch', accessRoles: [] },
    activeDealership: { id: 'd-1', legalName: 'Garage Nord AG' },
    memberships: [{ id: 'd-1', legalName: 'Garage Nord AG' }],
    entitlements: ['sales'],
    writableCapabilities,
  }),
})

const emptyDeals: FakeRoute = { match: /^\/sales\/deals$/, handler: () => ({ items: [], nextCursor: null }) }

describe('SalesListPage «Neue Offerte» (KAN-884)', () => {
  it('is hidden for a role that may not write offers', async () => {
    installFakeBackend([session(ALL_GATED_CAPABILITIES.filter((c) => c !== 'sales_offers')), emptyDeals])
    renderWithProviders(<SalesListPage />, { route: '/sales' })

    expect(await screen.findByText(i18n.t('salesList.emptyState.title'))).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: i18n.t('salesList.newOffer') })).toBeNull()
    expect(screen.queryByRole('button', { name: i18n.t('salesList.newOffer') })).toBeNull()
  })

  it('is shown, in the header and the empty state, for a role that may', async () => {
    installFakeBackend([session(ALL_GATED_CAPABILITIES), emptyDeals])
    renderWithProviders(<SalesListPage />, { route: '/sales' })

    expect(await screen.findByText(i18n.t('salesList.emptyState.title'))).toBeInTheDocument()
    expect(await screen.findAllByRole('link', { name: i18n.t('salesList.newOffer') })).toHaveLength(2)
  })
})
