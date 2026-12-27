// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, type FakeBackend } from '../../../test/fakeBackend'
import { seedSavedView } from '../../../test/savedViewUrl'
import type { IntegrationConnectionRead } from '../../../api/types'
import { IntegrationPlatformView } from './IntegrationPlatformView'

// KAN-1207 (UIR-04, ADR-377): Providers › connections on the toolbar line — one standard tab «Alle»
// counting every connection by a one-row read (never the search), the user's own views after it. The grid
// has no filters, so a view is its sort: applying one now sorts the grid (before, the old control saved a
// view that could not be opened).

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

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const all = () => document.querySelector<HTMLElement>('[data-view-tab="all"]')!
const LIST = /^\/integrations\/connections$/
const GRID_KEY = 'integrations.platform.connections'

const connection = (id: string, displayName: string) =>
  ({
    id, tenantId: 'dealership-1', tenantLabel: 'Garage Muster AG', providerId: 'prov-1', providerCode: 'auto_i_dat', displayName,
    environment: 'sandbox', status: 'connected', enabled: true, config: {}, lastVerifiedAt: null, lastError: null,
    secretSlots: [], version: 1,
  }) as unknown as IntegrationConnectionRead
const CONNECTIONS = [connection('conn-1', 'auto-i-dat Garage Nord'), connection('conn-2', 'Zeta Marktplatz')]

function serve(): FakeBackend {
  return installFakeBackend([
    { match: /^\/dealerships/, handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }) },
    { match: /^\/integrations\/providers$/, handler: () => ({ items: [] }) },
    {
      method: 'GET',
      match: LIST,
      handler: (req) =>
        req.params.get('limit') === '1'
          ? { items: CONNECTIONS.slice(0, 1), nextCursor: 'c', total: 37, totalIsEstimate: false }
          : req.params.get('q')
            ? { items: CONNECTIONS.slice(1), nextCursor: null, total: 1, totalIsEstimate: false }
            : { items: CONNECTIONS, nextCursor: null, total: 2, totalIsEstimate: false },
    },
  ])
}
const countReads = (backend: FakeBackend) => backend.callsTo(LIST, 'GET').filter((c) => c.params.get('limit') === '1')
const gridReads = (backend: FakeBackend) => backend.callsTo(LIST, 'GET').filter((c) => c.params.get('limit') !== '1')

afterEach(() => window.localStorage.clear())

describe('Providers › connections on the toolbar line (KAN-1207)', () => {
  it('one tab «Alle» counting every connection, never the search; the old controls are gone', async () => {
    const backend = serve()
    renderWithProviders(<IntegrationPlatformView />, { route: '/platform/providers?connectionsQ=zeta' })
    await screen.findByText('Zeta Marktplatz')

    await waitFor(() =>
      expect(all()).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label: t('integrationsList.views.all'), shown: '37' })),
    )
    expect(all()).toHaveAttribute('aria-pressed', 'true')
    expect(countReads(backend).every((c) => c.params.get('q') === null)).toBe(true)
    expect(document.querySelector('[data-views-trigger-label]')).toBeNull()
    expect(screen.getByRole('button', { name: t('common.gridToolbar.view') })).toBeInTheDocument()
  })

  it('an own view is a tab and applying it sorts the grid by its sort; «Alle» leaves it', async () => {
    seedSavedView(GRID_KEY, { id: 'v-1', name: 'Nach Status', snapshot: { sort: [{ field: 'status', direction: 'desc' }] } })
    const user = userEvent.setup()
    const backend = serve()
    renderWithProviders(<IntegrationPlatformView />, { route: '/platform/providers' })
    await screen.findByText('Zeta Marktplatz')

    await user.click(screen.getByRole('button', { name: /^Nach Status/ }))
    await waitFor(() => expect(gridReads(backend).at(-1)?.params.get('sort')).toBe('status:desc'))
    expect(screen.getByRole('button', { name: /^Nach Status/ })).toHaveAttribute('aria-pressed', 'true')

    await user.click(all())
    expect(all()).toHaveAttribute('aria-pressed', 'true')
  })

  it('a view saved from the line is a tab, current at once', async () => {
    const user = userEvent.setup()
    serve()
    renderWithProviders(<IntegrationPlatformView />, { route: '/platform/providers' })
    await screen.findByText('Zeta Marktplatz')

    await user.click(screen.getByRole('button', { name: t('common.viewsAndFilters.confirmSaveView') }))
    await user.type(await screen.findByRole('textbox', { name: t('common.viewsAndFilters.savePlaceholder') }), 'Meine{Enter}')
    const tab = await screen.findByRole('button', { name: /^Meine/ })
    await waitFor(() => expect(tab).toHaveAttribute('aria-pressed', 'true'))
    expect(all()).toHaveAttribute('aria-pressed', 'false')
  })

  it('refresh reads the «Alle» count again with the rows', async () => {
    const user = userEvent.setup()
    const backend = serve()
    renderWithProviders(<IntegrationPlatformView />, { route: '/platform/providers' })
    await screen.findByText('Zeta Marktplatz')
    await waitFor(() => expect(countReads(backend).length).toBe(1))

    await user.click(screen.getByRole('button', { name: t('common.refresh') }))
    await waitFor(() => expect(countReads(backend).length).toBe(2))
  })
})
