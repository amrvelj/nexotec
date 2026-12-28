// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { cleanup, waitFor } from '@testing-library/react'
import { Link, Route, Routes, useLocation } from 'react-router-dom'
import { act, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend, status } from '../../../test/fakeBackend'
import type { PartsArticleRead } from '../../../api/types'
import { ArticleDetailPage } from './ArticleDetailPage'
import { article, DEALERSHIP, location, summary } from '../test/articleFixtures'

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

function install(read: PartsArticleRead, writable = ['parts_articles'], patch?: (body: unknown) => unknown) {
  return installFakeBackend([
    { method: 'GET', match: ARTICLE, handler: () => read },
    { method: 'PATCH', match: ARTICLE, handler: (request: { body: unknown }) => (patch ? patch(request.body) : article({ version: 4 })) },
    {
      method: 'GET',
      match: new RegExp(`^/dealerships/${DEALERSHIP}/parts/articles$`),
      handler: () => ({
        items: [
          summary({ id: 'article-1' }),
          summary({ id: 'article-5', number: 'OL-5W30-NEU', name: 'Motoröl 5W-30 neu' }),
          summary({ id: 'article-7', number: 'OL-ALT', name: 'Öl Alternative' }),
        ],
        nextCursor: null,
        total: 3,
        totalIsEstimate: false,
      }),
    },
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
            <Link to="?dialog=edit">to the other dialog</Link>
            <Link to="?dialog=deactivate">to the same dialog</Link>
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
    expect(screen.getByText('CHF 19.99 · inkl. MWST')).toBeTruthy()
    expect(screen.getByText('CHF 0.43 · inkl. MWST')).toBeTruthy()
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

describe('the article\'s links and states (KAN-963, T3; decisions 121, 122)', () => {
  const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
  const openMenu = async (user: ReturnType<typeof userEvent.setup>) =>
    user.click(await screen.findByRole('button', { name: t('common.moreActions') }))
  const menuItem = (key: string) => screen.findByRole('menuitem', { name: new RegExp(t(key)) })

  it('«Nachfolger festlegen»: the article is found, chosen and saved with If-Match', async () => {
    const user = userEvent.setup()
    const backend = install(article())
    renderPage()
    await openMenu(user)
    await user.click(await menuItem('parts.articles.actions.successor'))
    expect(await screen.findByText(t('parts.choose.successorTitle'))).toBeTruthy()
    await user.type(screen.getByRole('textbox', { name: t('parts.choose.searchLabel') }), 'öl')
    // The article itself is not offered; the others are.
    await screen.findByText('Motoröl 5W-30 neu')
    expect(screen.getAllByRole('option').map((row) => row.textContent)).toEqual([
      expect.stringContaining('OL-5W30-NEU'),
      expect.stringContaining('OL-ALT'),
    ])
    await user.click(screen.getByText('Motoröl 5W-30 neu'))
    await waitFor(() => expect(backend.callsTo(ARTICLE, 'PATCH')).toHaveLength(1))
    const [call] = backend.callsTo(ARTICLE, 'PATCH')
    expect(call.headers.get('If-Match')).toBe('3')
    expect(call.body).toEqual({ replacedByArticleId: 'article-5' })
    await waitFor(() => expect(screen.queryByText(t('parts.choose.successorTitle'))).toBeNull())
  })

  it('a successor refused (a circle) is said in the dialog, which stays open', async () => {
    const user = userEvent.setup()
    install(article(), ['parts_articles'], () =>
      status(422, { error: { code: 'unprocessable', message: 'cycle', details: { reason: 'parts_successor_cycle' } } }),
    )
    renderPage('/parts/articles/article-1?dialog=successor')
    await user.type(await screen.findByRole('textbox', { name: t('parts.choose.searchLabel') }), 'neu')
    await user.click(await screen.findByText('Motoröl 5W-30 neu'))
    expect(await screen.findByText(t('apiRefusal.reasons.parts_successor_cycle'))).toBeTruthy()
    expect(screen.getByText(t('parts.choose.successorTitle'))).toBeTruthy()
  })

  it('«Alternative hinzufügen» sends the pair to make, an alternative is taken away from the overview by its pair (never a list)', async () => {
    const user = userEvent.setup()
    const alternative = { articleId: 'article-7', number: 'OL-ALT', name: 'Öl Alternative', isActive: true }
    // The save answers with the article as it stands; this one keeps its alternative.
    const backend = install(article({ alternatives: [alternative] }), ['parts_articles'], () => article({ alternatives: [alternative], version: 4 }))
    renderPage('/parts/articles/article-1?dialog=alternative')
    await user.type(await screen.findByRole('textbox', { name: t('parts.choose.searchLabel') }), 'öl')
    // Neither the article itself nor the alternative it has is offered.
    await screen.findByText('Motoröl 5W-30 neu')
    expect(screen.getAllByRole('option')).toHaveLength(1)
    await user.click(screen.getByText('Motoröl 5W-30 neu'))
    await waitFor(() => expect(backend.callsTo(ARTICLE, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(ARTICLE, 'PATCH')[0].body).toEqual({ addAlternativeIds: ['article-5'] })
    await user.click(screen.getByRole('button', { name: `${t('parts.articles.actions.removeAlternative')}: OL-ALT` }))
    await waitFor(() => expect(backend.callsTo(ARTICLE, 'PATCH')).toHaveLength(2))
    expect(backend.callsTo(ARTICLE, 'PATCH')[1].body).toEqual({ removeAlternativeIds: ['article-7'] })
    // With the version the first save answered.
    expect(backend.callsTo(ARTICLE, 'PATCH')[1].headers.get('If-Match')).toBe('4')
  })

  it('the successor is taken away from the overview with null', async () => {
    const user = userEvent.setup()
    const backend = install(article({ replacedBy: { articleId: 'article-5', number: 'OL-5W30-NEU', name: 'Motoröl 5W-30 neu', isActive: true } }))
    renderPage()
    await user.click(await screen.findByRole('button', { name: `${t('parts.articles.actions.removeSuccessor')}: OL-5W30-NEU` }))
    await waitFor(() => expect(backend.callsTo(ARTICLE, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(ARTICLE, 'PATCH')[0].body).toEqual({ replacedByArticleId: null })
  })

  it('«Als geprüft markieren» is offered while «new, not checked», asked once and saved', async () => {
    const user = userEvent.setup()
    const backend = install(article({ isUnchecked: true }))
    renderPage()
    await openMenu(user)
    await user.click(await menuItem('parts.articles.actions.check'))
    expect(await screen.findByText(t('parts.state.check.text', { number: 'OL-5W30-LL', name: 'Motoröl 5W-30 Longlife' }))).toBeTruthy()
    await user.click(screen.getByRole('button', { name: t('parts.articles.actions.check') }))
    await waitFor(() => expect(backend.callsTo(ARTICLE, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(ARTICLE, 'PATCH')[0].body).toEqual({ checked: true })
  })

  it('a checked article offers no «Als geprüft markieren»; an active one «Deaktivieren», an inactive one «Aktivieren»', async () => {
    const user = userEvent.setup()
    const backend = install(article({ isUnchecked: false, isActive: false }))
    renderPage()
    await openMenu(user)
    await screen.findByRole('menuitem', { name: new RegExp(t('parts.articles.actions.edit')) })
    expect(screen.queryByRole('menuitem', { name: new RegExp(t('parts.articles.actions.check')) })).toBeNull()
    expect(screen.queryByRole('menuitem', { name: new RegExp(`^${t('parts.articles.actions.deactivate')}`) })).toBeNull()
    await user.click(await menuItem('parts.articles.actions.activate'))
    await user.click(await screen.findByRole('button', { name: t('parts.articles.actions.activate') }))
    await waitFor(() => expect(backend.callsTo(ARTICLE, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(ARTICLE, 'PATCH')[0].body).toEqual({ isActive: true })
  })

  it('«Deaktivieren» asks once and saves', async () => {
    const user = userEvent.setup()
    const backend = install(article())
    renderPage('/parts/articles/article-1?dialog=deactivate')
    expect(await screen.findByText(t('parts.state.deactivate.title'))).toBeTruthy()
    await user.click(screen.getByRole('button', { name: t('parts.articles.actions.deactivate') }))
    await waitFor(() => expect(backend.callsTo(ARTICLE, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(ARTICLE, 'PATCH')[0].body).toEqual({ isActive: false })
  })

  it('KAN-1719: an answer that comes once another dialog is open closes only its own, and is shown', async () => {
    const user = userEvent.setup()
    let answer = () => {}
    const backend = install(article(), ['parts_articles'], () => new Promise((resolve) => (answer = () => resolve(article({ isActive: false, version: 4 })))))
    renderPage('/parts/articles/article-1?dialog=deactivate')
    await user.click(await screen.findByRole('button', { name: t('parts.articles.actions.deactivate') }))
    await waitFor(() => expect(backend.callsTo(ARTICLE, 'PATCH')).toHaveLength(1))
    // Browser back and another dialog: the address leaves the dialog that is being saved.
    await user.click(screen.getByText('to the other dialog'))
    const edit = await screen.findByRole('dialog', { name: t('parts.dialog.editTitle') })
    answer()
    // The answer is there: the inactive article offers «Aktivieren» once the dialog is left.
    await waitFor(() => expect(screen.getAllByText(t('parts.articles.marks.inactive')).length).toBeGreaterThan(0))
    // The router follows an address a moment after it was set.
    await act(() => new Promise((resolve) => setTimeout(resolve, 100)))
    expect(edit).toBeInTheDocument()
    expect(screen.getByTestId('search')).toHaveTextContent('?dialog=edit')
  })

  it('KAN-1719: the same dialog opened again is another one: the late answer to the first leaves it open', async () => {
    const user = userEvent.setup()
    let answer = () => {}
    const backend = install(article(), ['parts_articles'], () => new Promise((resolve) => (answer = () => resolve(article({ name: 'Motoröl neu', version: 4 })))))
    renderPage('/parts/articles/article-1?dialog=deactivate')
    await user.click(await screen.findByRole('button', { name: t('parts.articles.actions.deactivate') }))
    await waitFor(() => expect(backend.callsTo(ARTICLE, 'PATCH')).toHaveLength(1))
    await user.click(screen.getByText('to the other dialog'))
    await screen.findByRole('dialog', { name: t('parts.dialog.editTitle') })
    await user.click(screen.getByText('to the same dialog'))
    await screen.findByText(t('parts.state.deactivate.title'))
    answer()
    await waitFor(() => expect(screen.getAllByText('Motoröl neu').length).toBeGreaterThan(0))
    await act(() => new Promise((resolve) => setTimeout(resolve, 100)))
    expect(screen.getByTestId('search')).toHaveTextContent('?dialog=deactivate')
    expect(screen.getByText(t('parts.state.deactivate.title'))).toBeInTheDocument()
  })

  it('KAN-1719: an answer made before the article on screen is not shown over it', async () => {
    const user = userEvent.setup()
    // The change sent again under its Idempotency-Key is answered as the first time, two versions ago.
    install(article({ version: 5, name: 'Bremsbelag, neu benannt' }), ['parts_articles'], () => article({ version: 4, name: 'Bremsbelag, alter Name' }))
    renderPage('/parts/articles/article-1?dialog=deactivate')
    await user.click(await screen.findByRole('button', { name: t('parts.articles.actions.deactivate') }))
    await waitFor(() => expect(screen.getByTestId('search')).toHaveTextContent(/^$/))
    expect(screen.getAllByText(/Bremsbelag, neu benannt/).length).toBeGreaterThan(0)
    expect(screen.queryByText(/Bremsbelag, alter Name/)).not.toBeInTheDocument()
  })

  it('a reader who may not change articles gets none of these: no menu items, no dialog from the URL, no remove buttons (ADR-104)', async () => {
    const user = userEvent.setup()
    install(article({ isUnchecked: true, replacedBy: { articleId: 'article-5', number: 'OL-5W30-NEU', name: 'Motoröl 5W-30 neu', isActive: true } }), [])
    renderPage('/parts/articles/article-1?dialog=check')
    await screen.findByText('OL-5W30-NEU · Motoröl 5W-30 neu')
    expect(screen.queryByText(t('parts.state.check.title'))).toBeNull()
    expect(screen.queryByRole('button', { name: new RegExp(t('parts.articles.actions.removeSuccessor')) })).toBeNull()
    await openMenu(user)
    for (const key of ['successor', 'alternative', 'check', 'deactivate', 'keep', 'takeOff', 'merge']) {
      expect(screen.queryByRole('menuitem', { name: new RegExp(t(`parts.articles.actions.${key}`)) })).toBeNull()
    }
  })

  it('a merged article shows every change disabled with the reason and opens no dialog from the URL (ruling 205)', async () => {
    const user = userEvent.setup()
    install(article({ isActive: false, isUnchecked: true, mergedInto: { articleId: 'article-7', number: 'OL-5W30', name: 'Motoröl 5W-30', isActive: true } }))
    renderPage('/parts/articles/article-1?dialog=successor')
    await screen.findByText(t('parts.article.merged.title'))
    expect(screen.queryByText(t('parts.choose.successorTitle'))).toBeNull()
    await openMenu(user)
    for (const key of ['successor', 'alternative', 'check', 'activate', 'keep', 'merge']) {
      const item = await menuItem(`parts.articles.actions.${key}`)
      expect(item.hasAttribute('disabled') || item.getAttribute('data-disabled') === 'true').toBe(true)
    }
  })

  it('the picker\'s create path opens T4, the same dialog as «Neuer Artikel»', async () => {
    const user = userEvent.setup()
    install(article())
    renderPage('/parts/articles/article-1?dialog=successor')
    await user.click(await screen.findByRole('button', { name: t('parts.articles.newArticle') }))
    expect(await screen.findByRole('dialog', { name: t('parts.dialog.newTitle') })).toBeTruthy()
  })

  it('a stale version is said with «Neu laden», which reads the article again (If-Match)', async () => {
    const user = userEvent.setup()
    const backend = install(article({ isUnchecked: true }), ['parts_articles'], () =>
      status(409, { error: { code: 'conflict', message: 'stale', details: { currentVersion: 4 } } }),
    )
    renderPage('/parts/articles/article-1?dialog=check')
    await user.click(await screen.findByRole('button', { name: t('parts.articles.actions.check') }))
    const reload = await screen.findByRole('button', { name: t('parts.article.reload') })
    const reads = backend.callsTo(ARTICLE, 'GET').length
    await user.click(reload)
    await waitFor(() => expect(backend.callsTo(ARTICLE, 'GET').length).toBe(reads + 1))
    expect(screen.queryByRole('button', { name: t('parts.article.reload') })).toBeNull()
  })

  it('a dialog from the URL opens only where the menu offers it: no «check» on a checked article, no «activate» on an active one', async () => {
    install(article({ isUnchecked: false, isActive: true }))
    renderPage('/parts/articles/article-1?dialog=check')
    await screen.findByText('Motoröl 5W-30 Longlife')
    expect(screen.queryByText(t('parts.state.check.title'))).toBeNull()
    cleanup()
    install(article({ isActive: true }))
    renderPage('/parts/articles/article-1?dialog=activate')
    await screen.findByText('Motoröl 5W-30 Longlife')
    expect(screen.queryByText(t('parts.state.activate.title'))).toBeNull()
  })
})
