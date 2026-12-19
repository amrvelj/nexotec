// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useLocation } from 'react-router-dom'
import i18n from '../i18n'
import { renderWithProviders } from '../test/renderWithProviders'
import { installFakeBackend } from '../test/fakeBackend'
import type { IntegrationConnectionRead, IntegrationProviderRead } from '../api/types'
import { IntegrationPlatformView } from './IntegrationPlatformView'

// KAN-1239 — Providers › connections is paged by the server, so it sorts
// there: every column's header sends `sort=` to `GET /integrations/connections`
// and writes it to the URL under the grid's own key (ADR-056); the sort is
// part of the query key, so a new sort reads from the first page. The search
// still filters the rows in hand, so while a term is typed the grid loads the
// remaining pages: a connection not yet loaded is found too.

// A viewport of five rows: the grid's own prefetch (within ten rows of the
// end) stays quiet while the first page holds thirty, so only the search
// can be what reads the second page.
vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize()
    return {
      getVirtualItems: () =>
        Array.from({ length: Math.min(count, 5) }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
    }
  },
}))

const LIST = /^\/integrations\/connections$/

const PROVIDER = {
  id: 'prov-1', providerCode: 'auto_i_dat', displayName: 'auto-i-dat', category: 'vehicle_data',
  authType: 'oauth2_user_enrollment', capabilityCodes: [], requiredConfigKeys: [], requiredSecretSlots: ['client_secret'],
  supportsSandbox: true, platformOnly: false, docsUrl: null, version: 1,
} as unknown as IntegrationProviderRead

const connection = (id: string, displayName: string) =>
  ({
    id, tenantId: 'dealership-1', providerId: 'prov-1', providerCode: 'auto_i_dat', displayName,
    environment: 'sandbox', status: 'connected', enabled: true, config: {}, lastVerifiedAt: null, lastError: null,
    secretSlots: [{ slot: 'client_secret', rotatedAt: null }], version: 1,
  }) as unknown as IntegrationConnectionRead

const FIRST = connection('conn-1', 'auto-i-dat Garage Nord')
const FIRST_PAGE = [FIRST, ...Array.from({ length: 29 }, (_, i) => connection(`conn-f${i}`, `Garage ${i}`))]
const LATER = connection('conn-2', 'Zeta Marktplatz')

/** Two pages: the second is read only when asked for by its cursor. */
function install() {
  return installFakeBackend([
    { match: /^\/dealerships/, handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }) },
    { match: /^\/integrations\/providers$/, handler: () => ({ items: [PROVIDER] }) },
    {
      method: 'GET',
      match: LIST,
      handler: (request) =>
        request.url.searchParams.get('cursor') === 'page-2'
          ? { items: [LATER], nextCursor: null, total: 2, totalIsEstimate: false }
          : { items: FIRST_PAGE, nextCursor: 'page-2', total: 31, totalIsEstimate: false },
    },
  ])
}

function LocationProbe() {
  const location = useLocation()
  return <div data-testid="location-search">{location.search}</div>
}

const headers = () => screen.getAllByRole('columnheader').filter((h) => (h.textContent ?? '') !== '')
const header = (key: string) => headers().find((h) => h.textContent === i18n.t(key))!

afterEach(() => {
  cleanup()
  window.localStorage.clear()
})

describe('IntegrationPlatformView — sorted on the server, searched across every page (KAN-1239)', () => {
  it('offers every column as a server-side sort', async () => {
    install()
    renderWithProviders(<IntegrationPlatformView />, { route: '/platform/providers' })
    await screen.findByText('auto-i-dat Garage Nord')

    expect(headers().map((h) => h.textContent)).toEqual(
      ['dealership', 'displayName', 'provider', 'environment', 'status', 'lastVerified'].map((c) =>
        i18n.t(`integrationsList.columns.${c}`),
      ),
    )
    expect(headers().filter((h) => !h.hasAttribute('aria-sort')).map((h) => h.textContent)).toEqual([])
  })

  it.each([
    ['integrationsList.columns.dealership', 'dealershipLabel'],
    ['integrationsList.columns.displayName', 'displayName'],
    ['integrationsList.columns.provider', 'providerCode'],
    ['integrationsList.columns.environment', 'environment'],
    ['integrationsList.columns.status', 'status'],
    ['integrationsList.columns.lastVerified', 'lastVerifiedAt'],
  ])('a click on «%s» sends sort=%s and writes it to the URL', async (label, field) => {
    const backend = install()
    renderWithProviders(
      <>
        <LocationProbe />
        <IntegrationPlatformView />
      </>,
      { route: '/platform/providers' },
    )
    await screen.findByText('auto-i-dat Garage Nord')
    expect(backend.callsTo(LIST, 'GET')[0]?.params.get('sort')).toBeNull()

    await userEvent.click(header(label))

    await waitFor(() => expect(backend.callsTo(LIST, 'GET').at(-1)?.params.get('sort')).toBe(`${field}:asc`))
    // A new sort reads from the first page (the sort is in the query key).
    expect(backend.callsTo(LIST, 'GET').at(-1)?.params.get('cursor')).toBeNull()
    expect(backend.callsTo(LIST, 'GET').filter((c) => c.params.get('cursor') === 'page-2')).toEqual([])
    expect(screen.getByTestId('location-search').textContent).toContain(`connectionsSort=${field}%3Aasc`)
  })

  it('reads its sort from the URL key', async () => {
    const backend = install()
    renderWithProviders(<IntegrationPlatformView />, { route: '/platform/providers?connectionsSort=status:desc' })
    await screen.findByText('auto-i-dat Garage Nord')

    expect(backend.callsTo(LIST, 'GET')[0]?.params.get('sort')).toBe('status:desc')
    expect(header('integrationsList.columns.status').getAttribute('aria-sort')).toBe('descending')
  })

  it('typing a search loads the remaining pages, so a connection not yet loaded is found', async () => {
    const backend = install()
    renderWithProviders(<IntegrationPlatformView />, { route: '/platform/providers' })
    await screen.findByText('auto-i-dat Garage Nord')
    expect(backend.callsTo(LIST, 'GET').filter((c) => c.params.get('cursor') === 'page-2')).toEqual([])

    await userEvent.type(screen.getByPlaceholderText(i18n.t('integrationsList.searchPlaceholder')), 'zeta')

    expect(await screen.findByText('Zeta Marktplatz')).toBeInTheDocument()
    expect(backend.callsTo(LIST, 'GET').filter((c) => c.params.get('cursor') === 'page-2')).toHaveLength(1)
    expect(screen.queryByText('auto-i-dat Garage Nord')).not.toBeInTheDocument()
  })
})
