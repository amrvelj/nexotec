// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes, useLocation } from 'react-router-dom'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import type { PartsArticleRead } from '../../../api/types'
import { ArticleDetailPage } from './ArticleDetailPage'
import { article, DEALERSHIP, location } from '../test/articleFixtures'

// KAN-963 (T3): the article's page — its data, where it is kept, its prices per location, and
// (check 153) no purchase price for a reader without «see purchase prices and cost».

function install(read: PartsArticleRead) {
  return installFakeBackend([
    { method: 'GET', match: new RegExp(`^/dealerships/${DEALERSHIP}/parts/articles/article-1$`), handler: () => read },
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
