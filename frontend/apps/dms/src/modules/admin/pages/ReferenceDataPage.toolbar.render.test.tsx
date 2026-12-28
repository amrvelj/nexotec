// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithProviders } from '../../../test/renderWithProviders'
import i18n from '../../../i18n'
import { ALL_ENTITLEMENTS, installFakeBackend, referenceDataReads, type FakeBackend } from '../../../test/fakeBackend'
import { seedSavedView } from '../../../test/savedViewUrl'
import { ReferenceDataPage } from './ReferenceDataPage'

// KAN-1207 (UIR-04, ADR-377): Nexotec › Referenzdaten on the toolbar line — one standard tab «Alle» with the
// values the chosen list holds, the user's own views after it, the search on the tabs' line, every column
// filtering in the browser (ADR-338) from «Filter» and its heading, «Ansicht» (row height and the columns,
// which «Spalten» held) and refresh. The list picker stays above the grid: it chooses the data, not a view.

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
const LIST = /\/reference-data\/fuel_type$/

const value = (valueCode: string, labelDe: string, overrides: Record<string, unknown> = {}) => ({
  id: `v-${valueCode}`, listCode: 'fuel_type', valueCode, labelDe, labelFr: `${labelDe} (fr)`, labelIt: `${labelDe} (it)`,
  labelEn: `${labelDe} (en)`, active: true, sortOrder: 0, version: 1, createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-02T00:00:00Z',
  createdBy: null, updatedBy: null, ...overrides,
})
const VALUES = [value('petrol', 'Benzin', { labelIt: '' }), value('diesel', 'Diesel'), value('electric', 'Elektrisch')]

function serve(): FakeBackend {
  return installFakeBackend([
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'u-1', firstName: 'Pia', lastName: 'Plattform', email: 'pia@nexotec.ch', accessRoles: ['platform_admin'], isDealerManager: false },
        activeDealership: { id: 'dealership-1', legalName: 'Test Motors AG' },
        memberships: [{ id: 'dealership-1', legalName: 'Test Motors AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: [],
      }),
    },
    { method: 'GET', match: LIST, handler: () => ({ items: VALUES, nextCursor: null }) },
  ])
}
const table = () => screen.findByRole('table', { name: 'Werte der Referenzliste' })

afterEach(() => {
  cleanup()
  window.localStorage.clear()
})

describe('Referenzdaten on the toolbar line (KAN-1207)', () => {
  it('one tab «Alle» with the list\'s values, current; the search on the line; the old «Spalten» is gone', async () => {
    serve()
    renderWithProviders(<ReferenceDataPage />, { route: '/platform/content/reference' })
    await within(await table()).findByText('petrol')

    await waitFor(() => expect(all()).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label: t('referenceData.views.all'), shown: '3' })))
    expect(all()).toHaveAttribute('aria-pressed', 'true')
    expect(document.querySelector('[data-grid-toolbar] input')).toHaveAttribute('placeholder', t('referenceData.list.searchPlaceholder'))
    expect(screen.queryByRole('button', { name: 'Spalten' })).toBeNull()
    expect(screen.getByRole('button', { name: t('common.gridToolbar.view') })).toBeInTheDocument()
  })

  it('the search on the line narrows the values', async () => {
    const user = userEvent.setup()
    serve()
    renderWithProviders(<ReferenceDataPage />, { route: '/platform/content/reference' })
    const grid = await table()
    await within(grid).findByText('petrol')

    await user.type(document.querySelector<HTMLInputElement>('[data-grid-toolbar] input')!, 'elek')
    await waitFor(() => expect(within(grid).queryByText('petrol')).toBeNull())
    expect(within(grid).getByText('electric')).toBeInTheDocument()
  })

  it('the «Status» heading filters a missing language in the browser; «Alle» still counts every value and clears it', async () => {
    const user = userEvent.setup()
    serve()
    renderWithProviders(<ReferenceDataPage />, { route: '/platform/content/reference' })
    const grid = await table()
    await within(grid).findByText('diesel')

    await user.click(screen.getByRole('button', { name: t('common.gridFilter.headingOpen', { column: t('referenceData.columns.status') }) }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByLabelText(t('referenceData.missingShort')))
    await waitFor(() => expect(within(grid).queryByText('diesel')).toBeNull())
    expect(within(grid).getByText('petrol')).toBeInTheDocument()
    expect(all()).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label: t('referenceData.views.all'), shown: '3' }))
    await waitFor(() => expect(all()).toHaveAttribute('aria-pressed', 'false'))
    expect(await screen.findByRole('button', { name: t('common.gridToolbar.filterWithCount', { count: 1 }) })).toBeInTheDocument()
    await user.keyboard('{Escape}')

    await user.click(all())
    expect(await within(grid).findByText('diesel')).toBeInTheDocument()
    expect(all()).toHaveAttribute('aria-pressed', 'true')
  })

  it('an own view whose filter the grid does not offer is no tab\'s (ADR-102)', async () => {
    seedSavedView('platform.referenceData.values', {
      id: 'v-1', name: 'Alt', snapshot: { filters: [{ id: 'p', fieldId: 'retired', type: 'text', condition: 'equals', value: 'x' }] },
    }, 'u-1')
    const user = userEvent.setup()
    serve()
    renderWithProviders(<ReferenceDataPage />, { route: '/platform/content/reference' })
    await within(await table()).findByText('petrol')

    await user.click(screen.getByRole('button', { name: /^Alt/ }))
    await waitFor(() =>
      expect(Array.from(document.querySelectorAll('[data-view-tab]')).filter((el) => el.getAttribute('aria-pressed') === 'true')).toEqual([]),
    )
  })

  it('refresh reads the list again', async () => {
    const user = userEvent.setup()
    const backend = serve()
    renderWithProviders(<ReferenceDataPage />, { route: '/platform/content/reference' })
    await within(await table()).findByText('petrol')
    // The page reads its list through the batch endpoint (`/reference-data?listCodes=…`).
    const reads = () => referenceDataReads(backend, 'fuel_type').length
    const before = reads()

    await user.click(screen.getByRole('button', { name: t('common.refresh') }))
    await waitFor(() => expect(reads()).toBeGreaterThan(before))
  })
})
