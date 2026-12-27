// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import gridSchemas from '../../../api/gridSchemas.json'
import { ArticlesListPage } from './ArticlesListPage'
import { ARTICLES_PATH, CHIP_COUNTS_PATH, GRID_SCHEMA_PATH, summary } from '../test/articleFixtures'

// KAN-1076 (T2): each chip says how many articles it holds, from the server; the selected rows
// export and print in the columns shown, with no price in them (check 152).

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

// The export is verified by what it hands the (separately unit-tested) CSV builder.
const { exportSpy, printSpy } = vi.hoisted(() => ({ exportSpy: vi.fn(), printSpy: vi.fn() }))
vi.mock('../../../shared/grid/gridExport', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../shared/grid/gridExport')>()),
  exportRowsToCsv: exportSpy,
  printRows: printSpy,
}))

const COUNTS = {
  all: { count: 12480, isEstimate: false },
  withoutStock: { count: 3, isEstimate: false },
  unchecked: { count: 10000, isEstimate: true },
  inactive: { count: 0, isEstimate: false },
  listPriceOld: { count: 1, isEstimate: false },
}

function install() {
  return installFakeBackend([
    { method: 'GET', match: GRID_SCHEMA_PATH, handler: () => gridSchemas['/v1/dealerships/{dealership_id}/parts/articles'] },
    { method: 'GET', match: CHIP_COUNTS_PATH, handler: () => COUNTS },
    {
      method: 'GET',
      match: ARTICLES_PATH,
      handler: () => ({
        items: [
          summary(),
          summary({ id: 'article-2', number: 'GL-H7-55W', name: 'Glühlampe H7 55 W', kind: 'without_stock', isListPriceOld: true }),
        ],
        nextCursor: null,
        total: 2,
        totalIsEstimate: false,
      }),
    },
  ])
}

/** A tab of the toolbar line (KAN-1207), by its view id. */
function tab(id: string): HTMLElement {
  const el = document.querySelector<HTMLElement>(`[data-view-tab="${id}"]`)
  if (!el) throw new Error(`no tab ${id}`)
  return el
}
/** The tab's name as the line says it: the label and its count («≥ N» above the count threshold, U-07). */
const named = (id: string, count: string) => i18n.t('common.gridToolbar.viewWithCount', { label: i18n.t(`parts.articles.views.${id}`), shown: count })

describe('the articles list counts its tabs and exports (KAN-1076, T2; tabs since KAN-1207)', () => {
  it('each tab shows the count the server gives, «≥ N» above the count threshold', async () => {
    const backend = install()
    renderWithProviders(<ArticlesListPage />, { route: '/parts/articles' })
    await screen.findByText('OL-5W30-LL')

    await waitFor(() => expect(tab('all')).toHaveAttribute('aria-label', named('all', "12'480")))
    expect(tab('without_stock')).toHaveAttribute('aria-label', named('without_stock', '3'))
    expect(tab('unchecked')).toHaveAttribute('aria-label', named('unchecked', "≥ 10'000"))
    expect(tab('inactive')).toHaveAttribute('aria-label', named('inactive', '0'))
    expect(tab('list_price_old')).toHaveAttribute('aria-label', named('list_price_old', '1'))
    // Read once for the Betrieb, not per search or tab.
    await userEvent.click(tab('inactive'))
    await waitFor(() => expect(backend.callsTo(ARTICLES_PATH).some((call) => call.params.get('chip') === 'inactive')).toBe(true))
    expect(backend.callsTo(CHIP_COUNTS_PATH)).toHaveLength(1)
  })

  it('a refresh reads the counts again with the list', async () => {
    const backend = install()
    const user = userEvent.setup()
    renderWithProviders(<ArticlesListPage />, { route: '/parts/articles' })
    await screen.findByText('OL-5W30-LL')
    await waitFor(() => expect(backend.callsTo(CHIP_COUNTS_PATH)).toHaveLength(1))
    const listReads = backend.callsTo(ARTICLES_PATH).length

    await user.click(screen.getByRole('button', { name: i18n.t('common.refresh') }))

    await waitFor(() => expect(backend.callsTo(CHIP_COUNTS_PATH)).toHaveLength(2))
    expect(backend.callsTo(ARTICLES_PATH).length).toBeGreaterThan(listReads)
  })

  it('exports and prints the selected rows in the columns shown, with no price', async () => {
    exportSpy.mockClear()
    printSpy.mockClear()
    install()
    const user = userEvent.setup()
    renderWithProviders(<ArticlesListPage />, { route: '/parts/articles' })
    await screen.findByText('OL-5W30-LL')

    await user.click(screen.getByLabelText(i18n.t('common.selectAllLabel')))
    expect(await screen.findByText(i18n.t('parts.articles.selection.count', { count: 2 }))).toBeTruthy()
    await user.click(screen.getByRole('button', { name: i18n.t('parts.articles.selection.export') }))

    expect(exportSpy).toHaveBeenCalledTimes(1)
    const [filename, columns, rows] = exportSpy.mock.calls[0] as [
      string,
      { header: string; value: (row: unknown) => string }[],
      { number: string }[],
    ]
    expect(filename).toMatch(/^articles_\d{4}-\d{2}-\d{2}\.csv$/)
    // The columns the schema shows by default, in their order on screen.
    expect(columns.map((c) => c.header)).toEqual([
      i18n.t('parts.articles.columns.number'),
      i18n.t('parts.articles.columns.name'),
      i18n.t('parts.articles.columns.articleGroup'),
      i18n.t('parts.articles.columns.kind'),
    ])
    expect(rows.map((row) => row.number)).toEqual(['OL-5W30-LL', 'GL-H7-55W'])
    expect(columns.map((c) => c.value(rows[1]))).toEqual([
      'GL-H7-55W',
      'Glühlampe H7 55 W',
      expect.any(String),
      i18n.t('parts.article.kind.without_stock'),
    ])
    // Check 152: no price in what leaves the screen.
    const written = columns.flatMap((c) => [c.header, ...rows.map((row) => c.value(row))]).join(' ')
    expect(written).not.toMatch(/CHF|[Pp]reis|price/)

    await user.click(screen.getByRole('button', { name: i18n.t('parts.articles.selection.print') }))
    expect(printSpy).toHaveBeenCalledWith(i18n.t('parts.articles.title'), expect.any(Array), rows)
  })
})
