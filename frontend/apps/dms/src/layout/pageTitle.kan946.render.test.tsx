// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MantineProvider } from '@mantine/core'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import App from '../App'
import i18n from '../i18n'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, ALL_READABLE_MODULES, installFakeBackend } from '../test/fakeBackend'
import { location } from '../test/fixtures'
import { testTheme } from '../test/testTheme'

// KAN-946 — one `h1` per screen, and it says where one is (UI/UX Specification, § Typography): through the real
// route table, since a page inside a menu's layout shares the screen with that layout's own title.
// `architecture/page-title.test.ts` holds every routed page to having one at all.

const VEHICLE = {
  id: '0199b0a0-0000-7000-8000-000000000002', vehicleNumber: 'F-000001', vin: 'WVWZZZ1KZAW000001', make: 'Volkswagen', model: 'Golf',
  currentPlate: 'ZH 348117', stammnummer: null, typeApprovalNumber: null, firstRegistrationDate: '2021-03-01', vehicleStatus: 'active',
  catalogueMatchStatus: 'matched', catalogueVariantId: null, mergedIntoVehicleId: null, stockItem: null, version: 1,
  createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
}
const LOCATION = location({ id: 'loc-1', name: 'Zürich Nord' })

function openApp(path: string) {
  installFakeBackend([
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: {
          id: 'user-1', dealershipId: 'd-1', firstName: 'Anna', lastName: 'Chef', email: 'anna@example.ch',
          phone: null, role: 'gm', accessRoles: ['sales'], isDealerManager: true, employmentStatus: 'active',
          authIdentityId: 'auth-1', status: 'active', version: 1,
          createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
        },
        activeDealership: { id: 'd-1', legalName: 'Garage Muster AG', status: 'active' },
        memberships: [{ id: 'd-1', legalName: 'Garage Muster AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: ALL_GATED_CAPABILITIES,
        readableModules: ALL_READABLE_MODULES,
        isActiveDealershipManager: true,
      }),
    },
    { method: 'GET', match: /^\/dealerships\/d-1\/status$/, handler: () => ({ dealershipId: 'd-1', state: 'ok', attentionCount: 0, items: [] }) },
    { method: 'GET', match: /\/number-ranges$/, handler: () => ({ items: [] }) },
    { method: 'GET', match: /\/dealerships\/d-1\/locations\/loc-1$/, handler: () => LOCATION },
    { method: 'GET', match: /\/dealerships\/d-1\/locations$/, handler: () => ({ items: [LOCATION] }) },
    { method: 'GET', match: new RegExp(`/vehicle-mdm/${VEHICLE.id}$`), handler: () => VEHICLE },
    { method: 'GET', match: /\/contacts$/, handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }) },
  ])
  window.history.replaceState(null, '', path)
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MantineProvider theme={testTheme} env="test" withCssVariables={false} withGlobalClasses={false}>
        <App />
      </MantineProvider>
    </QueryClientProvider>,
  )
}

afterEach(() => window.history.replaceState(null, '', '/'))

describe('one h1 per screen (KAN-946)', () => {
  it.each([
    ['the dashboard', '/', () => i18n.t('shell.nav.dashboard')],
    ['a list', '/contacts', () => i18n.t('contactsList.title')],
    ['a screen of Verwaltung', '/administration/number-ranges', () => i18n.t('numberRanges.title')],
    ['a tab of a menu', '/administration/business/contact-groups', () => i18n.t('shell.nav.business')],
    ['a record’s detail screen', `/vehicles/${VEHICLE.id}`, () => /Volkswagen/],
    ['a page beneath a tab', '/administration/business/locations/loc-1', () => 'Zürich Nord'],
  ])('%s', async (_screen, path, title) => {
    openApp(path)
    expect(await screen.findByRole('heading', { level: 1, name: title() })).toBeInTheDocument()
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
  })
})
