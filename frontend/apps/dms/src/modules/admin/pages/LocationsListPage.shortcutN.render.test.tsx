// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor } from '@testing-library/react'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend } from '../../../test/fakeBackend'
import { location } from '../../../test/fixtures'
import { DmsShell } from '../../../layout/DmsShell'
import { LocationsListPage } from './LocationsListPage'

// KAN-946 (E2E 2026-12-03): «N» did nothing on the administration lists — their «Neu …» was a plain
// Button the shell's shortcut never finds. Through the real shell: on Verwaltung › Standorte, «N»
// opens «Neuer Standort», and the button is the kit's primary (filled, with the Plus icon).

vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize()
    return {
      getVirtualItems: () => Array.from({ length: count }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
    }
  },
}))

function renderLocations() {
  Object.defineProperty(window, 'innerWidth', { configurable: true, writable: true, value: 1920 })
  installFakeBackend([
    {
      method: 'GET',
      match: /\/me\/preferences\/ui$/,
      handler: () => ({ payload: { schemaVersion: 1, sidebarCollapsed: false, uiLanguage: 'de', density: 'default' } }),
    },
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: {
          id: 'user-1', dealershipId: 'dealership-1', firstName: 'Anna', lastName: 'Admin', email: 'admin@example.ch',
          phone: null, role: 'admin', accessRoles: ['admin'], isDealerManager: true, employmentStatus: 'active',
          authIdentityId: 'auth-1', status: 'active', version: 1,
          createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
        },
        activeDealership: { id: 'dealership-1', legalName: 'Test Motors AG' },
        memberships: [{ id: 'dealership-1', legalName: 'Test Motors AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: ALL_GATED_CAPABILITIES,
      }),
    },
    { method: 'GET', match: /\/dealerships\/dealership-1\/locations$/, handler: () => ({ items: [location({ id: 'loc-1', name: 'Zürich Nord' })] }) },
    { method: 'GET', match: /\/holiday-calendars$/, handler: () => ({ items: [] }) },
  ])
  return renderWithProviders(
    <DmsShell>
      <LocationsListPage />
    </DmsShell>,
    { route: '/administration/business/locations' },
  )
}

describe('«N» on an administration list (KAN-946)', () => {
  it('opens «Neuer Standort» on Verwaltung › Standorte', async () => {
    renderLocations()
    await screen.findByText('Zürich Nord')
    const name = i18n.t('locations.new')
    // The page mounts again inside the shell once the session is known; take the settled one.
    await waitFor(() => expect(document.querySelector('[data-shortcut="primary"]')).toHaveTextContent(name))
    expect(screen.queryByRole('dialog')).toBeNull()
    ;(document.activeElement as HTMLElement | null)?.blur()
    await waitFor(() => {
      fireEvent.keyDown(document.body, { key: 'n' })
      expect(screen.getByRole('dialog')).toBeInTheDocument()
    })
    expect(screen.getByRole('dialog')).toHaveTextContent(name)
  })
})
