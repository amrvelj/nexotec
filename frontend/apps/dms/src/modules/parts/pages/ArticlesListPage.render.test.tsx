// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { Route, Routes, useLocation, useParams } from 'react-router-dom'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import gridSchemas from '../../../api/gridSchemas.json'
import { ArticlesListPage } from './ArticlesListPage'
import { ARTICLES_PATH, GRID_SCHEMA_PATH, summary } from '../test/articleFixtures'

// KAN-963 (T2): the articles — search, chips, filters and sort sent to the server, every row
// opening its article.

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

function ArticleStandIn() {
  const { id } = useParams<{ id: string }>()
  return <p>article page {id}</p>
}

function install() {
  return installFakeBackend([
    // The fake backend serves a grid schema by its literal path only: the article's carries the Betrieb.
    { method: 'GET', match: GRID_SCHEMA_PATH, handler: () => gridSchemas['/v1/dealerships/{dealership_id}/parts/articles'] },
    {
      method: 'GET',
      match: ARTICLES_PATH,
      handler: () => ({
        items: [
          summary(),
          summary({ id: 'article-2', number: 'GL-H7-55W', name: 'Glühlampe H7 55 W', kind: 'without_stock', isListPriceOld: true, replacedByNumber: 'GL-H7-60W' }),
        ],
        nextCursor: null,
        total: 2,
        totalIsEstimate: false,
      }),
    },
  ])
}

function Search() {
  return <p data-testid="search">{useLocation().search}</p>
}

function renderList(route = '/parts/articles') {
  renderWithProviders(
    <Routes>
      <Route
        path="/parts/articles"
        element={
          <>
            <ArticlesListPage />
            <Search />
          </>
        }
      />
      <Route path="/parts/articles/:id" element={<ArticleStandIn />} />
    </Routes>,
    { route },
  )
}

describe('the articles list (KAN-963, T2)', () => {
  it('lists the articles with their kind, their marks and the successor of an old one', async () => {
    install()
    renderList()
    const row = (await screen.findByText('GL-H7-55W')).closest('[role="row"]')!
    expect(row.textContent).toContain(i18n.t('parts.article.kind.without_stock'))
    expect(row.textContent).toContain(i18n.t('parts.articles.marks.listPriceOld'))
    const stock = screen.getByText('OL-5W30-LL').closest('[role="row"]')!
    expect(stock.textContent).toContain(i18n.t('parts.article.kind.stock'))
    expect(stock.textContent).not.toContain(i18n.t('parts.articles.marks.listPriceOld'))
  })

  it('a chip and the search are the server\'s, and live in the URL', async () => {
    const backend = install()
    renderList()
    await screen.findByText('OL-5W30-LL')
    await userEvent.click(screen.getByRole('button', { name: i18n.t('parts.articles.chips.list_price_old') }))
    await waitFor(() => expect(backend.callsTo(ARTICLES_PATH).some((call) => call.params.get('chip') === 'list_price_old')).toBe(true))
    await userEvent.type(screen.getByPlaceholderText(i18n.t('parts.articles.searchPlaceholder')), 'oel')
    await waitFor(() => expect(backend.callsTo(ARTICLES_PATH).some((call) => call.params.get('q') === 'oel')).toBe(true))
    await waitFor(() => {
      const search = new URLSearchParams(screen.getByTestId('search').textContent ?? '')
      expect([search.get('chip'), search.get('q')]).toEqual(['list_price_old', 'oel'])
    })
  })

  it('a chip from a link is sent, an unknown one is not', async () => {
    const backend = install()
    renderList('/parts/articles?chip=unchecked')
    await screen.findByText('OL-5W30-LL')
    expect(backend.callsTo(ARTICLES_PATH).at(-1)!.params.get('chip')).toBe('unchecked')
  })

  it('an unknown chip from a link is not sent', async () => {
    const backend = install()
    renderList('/parts/articles?chip=under_minimum')
    await screen.findByText('OL-5W30-LL')
    expect(backend.callsTo(ARTICLES_PATH).every((call) => !call.params.has('chip'))).toBe(true)
  })

  it('a row opens its article, from its row menu', async () => {
    const user = userEvent.setup()
    install()
    renderList()
    await screen.findByText('OL-5W30-LL')
    const [menuButton] = screen.getAllByRole('button', { name: i18n.t('common.rowActionsLabel') })
    await user.click(menuButton)
    await user.click(await screen.findByRole('menuitem', { name: new RegExp(i18n.t('parts.articles.actions.open')) }))
    expect(await screen.findByText('article page article-1')).toBeTruthy()
  })
})
