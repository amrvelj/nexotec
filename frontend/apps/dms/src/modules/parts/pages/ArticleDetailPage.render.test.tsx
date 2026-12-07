// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { waitFor } from '@testing-library/react'
import { Route, Routes, useLocation } from 'react-router-dom'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend, status } from '../../../test/fakeBackend'
import type { PartsArticleRead } from '../../../api/types'
import { ArticleDetailPage } from './ArticleDetailPage'
import { article, DEALERSHIP, location } from '../test/articleFixtures'

// KAN-963 (T3): the article's page — its data, where it is kept, its prices per location, and
// (check 153) no purchase price for a reader without «see purchase prices and cost».

const ARTICLE = new RegExp(`^/dealerships/${DEALERSHIP}/parts/articles/article-1$`)

function me(writable: string[], accessRoles = ['parts']) {
  return {
    method: 'GET' as const,
    match: /\/auth\/me$/,
    handler: () => ({
      user: { id: 'user-1', dealershipId: DEALERSHIP, firstName: 'Pia', lastName: 'Teile', email: 'pt@example.ch', phone: null, role: 'parts',
        accessRoles, isDealerManager: false, employmentStatus: 'active', authIdentityId: 'auth-1', status: 'active', version: 1,
        createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z' },
      activeDealership: { id: DEALERSHIP, legalName: 'Garage Muster AG', status: 'active' },
      memberships: [{ id: DEALERSHIP, legalName: 'Garage Muster AG' }],
      entitlements: ALL_ENTITLEMENTS,
      writableCapabilities: writable,
    }),
  }
}

function install(read: PartsArticleRead, writable = ['parts_articles']) {
  return installFakeBackend([
    { method: 'GET', match: ARTICLE, handler: () => read },
    {
      method: 'POST',
      match: new RegExp(`^/dealerships/${DEALERSHIP}/parts/articles/article-1/list-price-confirmation$`),
      handler: () => article({ version: 4, locations: [location({ listPriceOld: false })] }),
    },
    me(writable),
  ])
}

function Search() {
  return <p data-testid="search">{useLocation().search}</p>
}

function renderPage(route = '/parts/articles/article-1') {
  renderWithProviders(
    <Routes>
      <Route
        path="/parts/articles/:id"
        element={
          <>
            <ArticleDetailPage />
            <Search />
          </>
        }
      />
    </Routes>,
    { route },
  )
}

describe('the article (KAN-963, T3)', () => {
  it('shows the article, its pack, its suppliers\' numbers and where it is kept', async () => {
    install(article())
    renderPage()
    expect(await screen.findByText('Motoröl 5W-30 Longlife')).toBeTruthy()
    expect(screen.getByText('Fass zu 60 l')).toBeTruthy()
    expect(screen.getByText('Beispiel Autoteile AG: BA-20100')).toBeTruthy()
    expect(screen.getByText('Öllager')).toBeTruthy()
    expect(screen.getByText('60 / 200')).toBeTruthy()
  })

  it('shows each location\'s prices as every CHF amount reads (ADR-076), to the Rappen', async () => {
    install(
      article({
        locations: [
          location({
            purchase: { price: { amount: '8.2000', entered: null, since: '2026-12-01T08:00:00Z', byName: 'Anna Chef' } },
            listPrice: { amount: '19.9900', entered: 'gross', since: '2026-12-01T08:00:00Z', byName: 'Anna Chef' },
            manualPrice: { amount: '0.4250', entered: 'gross', since: '2026-12-01T08:00:00Z', byName: 'Anna Chef' },
            salesPrice: { amount: '0.4250', source: 'manual', entered: 'gross', since: '2026-12-01T08:00:00Z' },
          }),
        ],
      }),
    )
    renderPage('/parts/articles/article-1?tab=prices')
    expect(await screen.findByText('CHF 8.20')).toBeTruthy()
    expect(screen.getByText('CHF 19.99 · inkl. MwSt.')).toBeTruthy()
    expect(screen.getByText('CHF 0.43 · inkl. MwSt.')).toBeTruthy()
    expect(screen.queryByText(/19\.9900|8\.2000/)).toBeNull()
  })

  it('check 153: without the right the API sends no purchase block, and the page shows no purchase price', async () => {
    install(article({ locations: [location({ purchase: null })] }))
    renderPage('/parts/articles/article-1?tab=prices')
    await screen.findByText(i18n.t('parts.article.prices.list'))
    expect(screen.queryByText(i18n.t('parts.article.prices.purchase'))).toBeNull()
    expect(screen.queryByText(/8\.4/)).toBeNull()
  })

  it('a merged article names the one it went into', async () => {
    install(article({ isActive: false, mergedInto: { articleId: 'article-7', number: 'OL-5W30', name: 'Motoröl 5W-30', isActive: true } }))
    renderPage()
    expect(await screen.findByText(i18n.t('parts.article.merged.title'))).toBeTruthy()
    expect(screen.getByRole('link', { name: 'OL-5W30 · Motoröl 5W-30' }).getAttribute('href')).toBe('/parts/articles/article-7')
  })

  it('the tab lives in the URL', async () => {
    install(article())
    renderPage()
    await userEvent.click(await screen.findByRole('tab', { name: new RegExp(i18n.t('parts.article.tabs.prices')) }))
    expect(await screen.findByText(i18n.t('parts.article.prices.list'))).toBeTruthy()
    expect(screen.getByTestId('search').textContent).toBe('?tab=prices')
  })

  it('without the right, no proposal from the purchase price is called «no price»', async () => {
    install(article({ locations: [location({ purchase: null, listPrice: null, salesPrice: null })] }))
    renderPage('/parts/articles/article-1?tab=prices')
    await screen.findByText(i18n.t('parts.article.prices.sales'))
    expect(screen.queryByText(i18n.t('parts.article.prices.noSalesPrice'))).toBeNull()
  })
})

describe('the article\'s actions (KAN-963, T3)', () => {
  it('«Listenpreis bestätigen» records the list price again, with If-Match (ruling 220)', async () => {
    const user = userEvent.setup()
    const backend = install(article({ isListPriceOld: true, locations: [location({ listPriceOld: true })] }))
    renderPage('/parts/articles/article-1?tab=prices')
    await user.click(await screen.findByRole('button', { name: i18n.t('parts.article.prices.confirmList') }))
    await waitFor(() => expect(backend.callsTo(/list-price-confirmation$/, 'POST')).toHaveLength(1))
    const [call] = backend.callsTo(/list-price-confirmation$/, 'POST')
    expect(call.headers.get('If-Match')).toBe('3')
    expect(call.body).toEqual({ locationId: 'location-1' })
  })

  it('a reader who may not change articles gets no «Bearbeiten» and no confirmation (ADR-104)', async () => {
    install(article(), [])
    renderPage('/parts/articles/article-1?tab=prices')
    await screen.findByText(i18n.t('parts.article.prices.list'))
    expect(screen.queryByRole('button', { name: i18n.t('parts.articles.actions.edit') })).toBeNull()
    expect(screen.queryByRole('button', { name: i18n.t('parts.article.prices.confirmList') })).toBeNull()
  })

  it('«Bearbeiten» is the alternative action and opens T4, its state in the URL (ADR-061)', async () => {
    const user = userEvent.setup()
    install(article())
    renderPage()
    await user.click(await screen.findByRole('button', { name: i18n.t('parts.articles.actions.edit') }))
    expect(await screen.findByText(i18n.t('parts.dialog.editTitle'))).toBeTruthy()
    expect(screen.getByTestId('search').textContent).toBe('?dialog=edit')
  })

  it('the overflow is the row menu: «Bearbeiten» there opens T4 too', async () => {
    const user = userEvent.setup()
    install(article())
    renderPage()
    await user.click(await screen.findByRole('button', { name: i18n.t('common.moreActions') }))
    await user.click(await screen.findByRole('menuitem', { name: new RegExp(i18n.t('parts.articles.actions.edit')) }))
    expect(await screen.findByText(i18n.t('parts.dialog.editTitle'))).toBeTruthy()
  })

  it('a merged article offers no «Bearbeiten»: the row menu shows it disabled with the reason (ruling 205)', async () => {
    const user = userEvent.setup()
    install(article({ isActive: false, mergedInto: { articleId: 'article-7', number: 'OL-5W30', name: 'Motoröl 5W-30', isActive: true } }))
    renderPage('/parts/articles/article-1?dialog=edit')
    await screen.findByText(i18n.t('parts.article.merged.title'))
    expect(screen.queryByRole('button', { name: i18n.t('parts.articles.actions.edit') })).toBeNull()
    expect(screen.queryByText(i18n.t('parts.dialog.editTitle'))).toBeNull()
    await user.click(screen.getByRole('button', { name: i18n.t('common.moreActions') }))
    const item = await screen.findByRole('menuitem', { name: new RegExp(i18n.t('parts.articles.actions.edit')) })
    expect(item.hasAttribute('disabled') || item.getAttribute('data-disabled') === 'true').toBe(true)
    expect(item.textContent).toContain(i18n.t('parts.article.merged.noChanges'))
  })

  it('?dialog=edit opens the article dialog (T4) on the article', async () => {
    install(article())
    renderPage('/parts/articles/article-1?dialog=edit')
    expect(await screen.findByText(i18n.t('parts.dialog.editTitle'))).toBeTruthy()
  })

  it('check 152: the technician, refused the article, sees no price', async () => {
    installFakeBackend([
      { method: 'GET', match: ARTICLE, handler: () => status(403, { error: { code: 'forbidden', message: 'no' } }) },
      me([], ['technician']),
    ])
    renderPage('/parts/articles/article-1?tab=prices')
    expect(await screen.findByText(i18n.t('parts.article.loadError'))).toBeTruthy()
    expect(screen.queryByText(/CHF/)).toBeNull()
  })
})
