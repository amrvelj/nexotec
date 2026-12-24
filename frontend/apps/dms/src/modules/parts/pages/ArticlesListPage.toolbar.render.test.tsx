// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, type FakeBackend } from '../../../test/fakeBackend'
import { seedSavedView } from '../../../test/savedViewUrl'
import gridSchemas from '../../../api/gridSchemas.json'
import { ArticlesListPage } from './ArticlesListPage'
import { ARTICLES_PATH, CHIP_COUNTS_PATH, GRID_SCHEMA_PATH, summary } from '../test/articleFixtures'

// KAN-1207 (UIR-04, ADR-377): the articles list (T2) on the toolbar line — «Alle» and the four chips
// (KAN-963, KAN-1076) are tabs with the server's counts, one current at a time, in the URL as before
// (`chip=…`); own views remember their tab (ADR-416), and one saved on a retired tab is no tab's.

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

const one = (count: number) => ({ count, isEstimate: false })

function install(): FakeBackend {
  return installFakeBackend([
    { method: 'GET', match: GRID_SCHEMA_PATH, handler: () => gridSchemas['/v1/dealerships/{dealership_id}/parts/articles'] },
    {
      method: 'GET',
      match: CHIP_COUNTS_PATH,
      handler: () => ({ all: one(9), withoutStock: one(2), unchecked: one(3), listPriceOld: one(1), inactive: one(0) }),
    },
    { method: 'GET', match: ARTICLES_PATH, handler: () => ({ items: [summary()], nextCursor: null, total: 1, totalIsEstimate: false }) },
  ])
}

const tab = (id: string) => document.querySelector<HTMLElement>(`[data-view-tab="${id}"]`)!
const noTabPressed = () =>
  expect(Array.from(document.querySelectorAll('[data-view-tab]')).filter((el) => el.getAttribute('aria-pressed') === 'true')).toEqual([])

afterEach(() => window.localStorage.clear())

describe('ArticlesListPage — the toolbar line (KAN-1207)', () => {
  it('«Alle» and the four chips are the tabs, in their order; the old panels are gone', async () => {
    install()
    renderWithProviders(<ArticlesListPage />, { route: '/parts/articles' })
    await screen.findByText(summary().number)
    const ids = Array.from(document.querySelectorAll('[data-view-tab]')).map((el) => el.getAttribute('data-view-tab'))
    expect(ids).toEqual(['all', 'without_stock', 'unchecked', 'list_price_old', 'inactive'])
    expect(tab('all')).toHaveAttribute('aria-pressed', 'true')
    expect(screen.queryByRole('button', { name: i18n.t('common.columnPanel.trigger') })).toBeNull()
    expect(screen.getByRole('button', { name: i18n.t('common.gridToolbar.view') })).toBeInTheDocument()
  })

  it('a tab sends its chip and is the current one; «Alle» sends none', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderWithProviders(<ArticlesListPage />, { route: '/parts/articles' })
    await screen.findByText(summary().number)

    await user.click(tab('without_stock'))
    await waitFor(() => expect(backend.callsTo(ARTICLES_PATH).at(-1)!.params.get('chip')).toBe('without_stock'))
    expect(tab('without_stock')).toHaveAttribute('aria-pressed', 'true')
    await user.click(tab('all'))
    await waitFor(() => expect(backend.callsTo(ARTICLES_PATH).at(-1)!.params.get('chip')).toBeNull())
  })

  it('an own view saved on a chip opens that chip again', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderWithProviders(<ArticlesListPage />, { route: '/parts/articles?chip=unchecked' })
    await screen.findByText(summary().number)

    await user.click(screen.getByRole('button', { name: new RegExp(i18n.t('common.viewsAndFilters.confirmSaveView')) }))
    await user.type(screen.getByPlaceholderText(i18n.t('common.viewsAndFilters.savePlaceholder')), 'Zu prüfen{Enter}')
    await user.click(tab('all'))
    await waitFor(() => expect(backend.callsTo(ARTICLES_PATH).at(-1)!.params.get('chip')).toBeNull())

    await user.click(screen.getByRole('button', { name: /^Zu prüfen/ }))
    await waitFor(() => expect(backend.callsTo(ARTICLES_PATH).at(-1)!.params.get('chip')).toBe('unchecked'))
    expect(screen.getByRole('button', { name: /^Zu prüfen/ })).toHaveAttribute('aria-pressed', 'true')
  })

  it('an own view saved on a tab the list no longer has opens «Alle» and no tab is current (ADR-102, ADR-416)', async () => {
    seedSavedView('parts.articles', { id: 'v-1', name: 'Alter Tab', snapshot: { filters: [], scope: 'retired' } })
    const user = userEvent.setup()
    const backend = install()
    renderWithProviders(<ArticlesListPage />, { route: '/parts/articles?chip=inactive' })
    await screen.findByText(summary().number)

    await user.click(screen.getByRole('button', { name: /^Alter Tab/ }))
    await waitFor(() => expect(backend.callsTo(ARTICLES_PATH).at(-1)!.params.get('chip')).toBeNull())
    noTabPressed()
  })
})
