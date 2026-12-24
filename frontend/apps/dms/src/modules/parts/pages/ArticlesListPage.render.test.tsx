// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { Route, Routes, useLocation, useParams } from 'react-router-dom'
import { screen, waitFor } from '@testing-library/react'
import type { FilterPredicate } from '@nexotec/ui-kit'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { SavedViewUrlProbe, expectViewInUrl, seedSavedView } from '../../../test/savedViewUrl'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend, status } from '../../../test/fakeBackend'
import gridSchemas from '../../../api/gridSchemas.json'
import { ArticlesListPage } from './ArticlesListPage'
import { expectRowMenuLinks } from '../../../test/rowMenuLink'
import { ARTICLES_PATH, DEALERSHIP, GRID_SCHEMA_PATH, summary } from '../test/articleFixtures'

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
  return <p>article page {id}{useLocation().search}</p>
}

function install(writable?: string[]) {
  return installFakeBackend([
    ...(writable ? [me(writable)] : []),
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

function me(writable: string[]) {
  return {
    method: 'GET' as const,
    match: /\/auth\/me$/,
    handler: () => ({
      user: { id: 'user-1', dealershipId: DEALERSHIP, firstName: 'Tom', lastName: 'Technik', email: 'tt@example.ch', phone: null, role: 'aftersales',
        accessRoles: ['aftersales'], isDealerManager: false, employmentStatus: 'active', authIdentityId: 'auth-1', status: 'active', version: 1,
        createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z' },
      activeDealership: { id: DEALERSHIP, legalName: 'Garage Muster AG', status: 'active' },
      memberships: [{ id: DEALERSHIP, legalName: 'Garage Muster AG' }],
      entitlements: ALL_ENTITLEMENTS,
      writableCapabilities: writable,
    }),
  }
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
  // KAN-1078: a technician (no article read) is refused; the list says so as the app's refusal,
  // not as a failed load, and offers no retry that would be refused again.
  it('a refused read shows the app\'s refusal, not «could not be loaded», and no retry (KAN-1078)', async () => {
    installFakeBackend([
      { method: 'GET', match: GRID_SCHEMA_PATH, handler: () => gridSchemas['/v1/dealerships/{dealership_id}/parts/articles'] },
      { method: 'GET', match: ARTICLES_PATH, handler: () => status(403, { error: { code: 'forbidden', message: 'no' } }) },
    ])
    renderList()
    expect(await screen.findByText(i18n.t('apiRefusal.forbidden'))).toBeTruthy()
    expect(screen.queryByText(i18n.t('parts.articles.loadError'))).toBeNull()
    expect(screen.queryByRole('button', { name: i18n.t('common.retry') })).toBeNull()
  })

  it('a failed read (not a refusal) still says the articles could not be loaded, with a retry (KAN-1078)', async () => {
    installFakeBackend([
      { method: 'GET', match: GRID_SCHEMA_PATH, handler: () => gridSchemas['/v1/dealerships/{dealership_id}/parts/articles'] },
      { method: 'GET', match: ARTICLES_PATH, handler: () => status(500, { error: { code: 'internal_error', message: 'boom' } }) },
    ])
    renderList()
    expect(await screen.findByText(i18n.t('parts.articles.loadError'))).toBeTruthy()
    expect(screen.getByRole('button', { name: i18n.t('common.retry') })).toBeTruthy()
  })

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
    await userEvent.click(document.querySelector<HTMLElement>('[data-view-tab="list_price_old"]')!)
    await waitFor(() => expect(backend.callsTo(ARTICLES_PATH).some((call) => call.params.get('chip') === 'list_price_old')).toBe(true))
    await userEvent.type(screen.getByPlaceholderText(i18n.t('parts.articles.searchPlaceholder')), 'oel')
    await waitFor(() => expect(backend.callsTo(ARTICLES_PATH).some((call) => call.params.get('q') === 'oel')).toBe(true))
    await waitFor(() => {
      const search = new URLSearchParams(screen.getByTestId('search').textContent ?? '')
      expect([search.get('chip'), search.get('q')]).toEqual(['list_price_old', 'oel'])
    })
  })

  it('a chip from a link is sent', async () => {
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

  it('«Neuer Artikel» opens T4 for a role that writes articles', async () => {
    const user = userEvent.setup()
    install()
    renderList()
    await user.click(await screen.findByRole('button', { name: i18n.t('parts.articles.newArticle') }))
    // The button and the dialog's title read alike: the dialog is found by its role.
    expect(await screen.findByRole('dialog', { name: i18n.t('parts.dialog.newTitle') })).toBeTruthy()
  })

  it('a role that may not write articles gets no «Neuer Artikel» and no «Bearbeiten» in the row menu (ADR-104)', async () => {
    const user = userEvent.setup()
    install([])
    renderList()
    await screen.findByText('OL-5W30-LL')
    expect(screen.queryByRole('button', { name: i18n.t('parts.articles.newArticle') })).toBeNull()
    const [menuButton] = screen.getAllByRole('button', { name: i18n.t('common.rowActionsLabel') })
    await user.click(menuButton)
    await screen.findByRole('menuitem', { name: new RegExp(i18n.t('parts.articles.actions.open')) })
    expect(screen.queryByRole('menuitem', { name: new RegExp(i18n.t('parts.articles.actions.edit')) })).toBeNull()
  })

  it('the row menu\'s «Bearbeiten» opens T4 on the article\'s page', async () => {
    const user = userEvent.setup()
    install()
    renderList()
    await screen.findByText('OL-5W30-LL')
    const [menuButton] = screen.getAllByRole('button', { name: i18n.t('common.rowActionsLabel') })
    await user.click(menuButton)
    await user.click(await screen.findByRole('menuitem', { name: new RegExp(i18n.t('parts.articles.actions.edit')) }))
    expect(await screen.findByText('article page article-1?dialog=edit')).toBeTruthy()
  })

  it('the row menu carries the article\'s changes, each opening on the article\'s page (ADR-061)', async () => {
    const user = userEvent.setup()
    install()
    renderList()
    await screen.findByText('OL-5W30-LL')
    const [menuButton] = screen.getAllByRole('button', { name: i18n.t('common.rowActionsLabel') })
    await user.click(menuButton)
    await user.click(await screen.findByRole('menuitem', { name: new RegExp(i18n.t('parts.articles.actions.successor')) }))
    expect(await screen.findByText('article page article-1?dialog=successor')).toBeTruthy()
  })

  it('«Zusammenführen» in the row menu opens on the article\'s page', async () => {
    const user = userEvent.setup()
    install()
    renderList()
    await screen.findByText('OL-5W30-LL')
    const [menuButton] = screen.getAllByRole('button', { name: i18n.t('common.rowActionsLabel') })
    await user.click(menuButton)
    await user.click(await screen.findByRole('menuitem', { name: new RegExp(i18n.t('parts.articles.actions.merge')) }))
    expect(await screen.findByText('article page article-1?dialog=merge')).toBeTruthy()
  })
})

// KAN-1107: a saved view's sort and filters both reach the URL, over a sort it already held.
describe('the articles list — applying a saved view (KAN-1107)', () => {
  it('puts both the view’s sort and its filters into the URL', async () => {
    const predicate: FilterPredicate = { id: 'p1', fieldId: 'kind', type: 'select', condition: 'is', value: 'with_stock' }
    seedSavedView('parts.articles', { id: 'v1', name: 'Meine Lagerartikel', snapshot: { sort: [{ field: 'name', direction: 'desc' }], filters: [predicate] } })
    install()
    renderWithProviders(
      <>
        <SavedViewUrlProbe />
        <ArticlesListPage />
      </>,
      { route: '/parts/articles?sort=number:asc' },
    )

    // KAN-1207: an own view is a tab of the toolbar line.
    await userEvent.setup().click(await screen.findByRole('button', { name: /^Meine Lagerartikel/ }))
    await expectViewInUrl('name:desc', [predicate])
  })
})

describe('the articles list — the row menu (FR-UI-05, KAN-947)', () => {
  it('holds «Öffnen», «In neuem Tab öffnen» and «Link kopieren»; the new tab opens the article', async () => {
    const user = userEvent.setup()
    install()
    renderList()
    await screen.findByText('OL-5W30-LL')
    const [menuButton] = screen.getAllByRole('button', { name: i18n.t('common.rowActionsLabel') })
    await expectRowMenuLinks(user, menuButton, [i18n.t('parts.articles.actions.open')], '/parts/articles/article-1')
  })
})
