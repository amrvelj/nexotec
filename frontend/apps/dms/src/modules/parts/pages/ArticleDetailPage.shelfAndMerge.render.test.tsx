// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import { Route, Routes, useLocation, useParams } from 'react-router-dom'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { keyByKey } from '../../../test/keyByKey'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend, status } from '../../../test/fakeBackend'
import type { PartsArticleRead } from '../../../api/types'
import { ArticleDetailPage } from './ArticleDetailPage'
import { article, DEALERSHIP, location, summary } from '../test/articleFixtures'

// KAN-963 PR 14 (T3): «Ins Lager nehmen», «Aus dem Lager nehmen» (module Parts, ADR-258) and
// «Zusammenführen» (ruling 205).

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const BASE = `^/dealerships/${DEALERSHIP}/parts/articles`
const ARTICLE = new RegExp(`${BASE}/article-1$`)
const OTHER = summary({ id: 'article-5', number: 'OL-5W30-NEU', name: 'Motoröl 5W-30 neu' })

function install(read: PartsArticleRead, over: { entitlements?: string[]; merge?: () => unknown; locations?: () => unknown } = {}) {
  return installFakeBackend([
    { method: 'GET', match: ARTICLE, handler: () => read },
    { method: 'GET', match: new RegExp(`${BASE}/article-5$`), handler: () => article({ ...OTHER, version: 7 }) },
    {
      method: 'GET',
      match: new RegExp(`${BASE}$`),
      handler: () => ({ items: [summary({ id: 'article-1' }), OTHER], nextCursor: null, total: 2, totalIsEstimate: false }),
    },
    {
      method: 'GET',
      match: new RegExp(`^/dealerships/${DEALERSHIP}/locations$`),
      handler: over.locations ?? (() => ({ items: [{ id: 'location-1', name: 'Hauptsitz' }, { id: 'location-2', name: 'Filiale' }] })),
    },
    {
      method: 'GET',
      match: new RegExp(`^/dealerships/${DEALERSHIP}/parts/suppliers$`),
      handler: () => ({ items: [{ contactId: 'contact-9', name: 'Beispiel Autoteile AG', isSupplier: true }], nextCursor: null, total: 1, totalIsEstimate: false }),
    },
    { method: 'PUT', match: new RegExp(`${BASE}/article-1/stock-keeping$`), handler: () => article({ version: 4 }) },
    { method: 'DELETE', match: new RegExp(`${BASE}/article-1/stock-keeping(/location-\\d)?$`), handler: () => article({ kind: 'without_stock', locations: [], version: 4 }) },
    { method: 'POST', match: new RegExp(`${BASE}/article-\\d/merge$`), handler: over.merge ?? (() => article({ version: 4 })) },
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'user-1', dealershipId: DEALERSHIP, firstName: 'Pia', lastName: 'Teile', email: 'pt@example.ch', phone: null, role: 'parts',
          accessRoles: ['parts'], isDealerManager: false, employmentStatus: 'active', authIdentityId: 'auth-1', status: 'active', version: 1,
          createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z' },
        activeDealership: { id: DEALERSHIP, legalName: 'Garage Muster AG', status: 'active' },
        memberships: [{ id: DEALERSHIP, legalName: 'Garage Muster AG' }],
        entitlements: over.entitlements ?? ALL_ENTITLEMENTS,
        writableCapabilities: ['parts_articles'],
      }),
    },
  ])
}

function Where() {
  const { id } = useParams()
  return <p data-testid="where">{`${id}${useLocation().search}`}</p>
}

function renderPage(route = '/parts/articles/article-1') {
  renderWithProviders(
    <Routes>
      <Route
        path="/parts/articles/:id"
        element={
          <>
            <ArticleDetailPage />
            <Where />
          </>
        }
      />
    </Routes>,
    { route },
  )
}

const openMenu = async (user: ReturnType<typeof userEvent.setup>) => user.click(await screen.findByRole('button', { name: t('common.moreActions') }))
const menuItem = (key: string) => screen.findByRole('menuitem', { name: new RegExp(t(key)) })
const field = (label: string) => screen.getByRole('textbox', { name: (name) => name === label || name.startsWith(`${label} `) || name.startsWith(`${label}*`) })

describe('«Ins Lager nehmen» and «Aus dem Lager nehmen» (KAN-963, T3; module Parts)', () => {
  it('keeps the article at a location it is not kept at yet: storage place required, saved with If-Match', async () => {
    const user = userEvent.setup()
    const backend = install(article())
    renderPage()
    await openMenu(user)
    await user.click(await menuItem('parts.articles.actions.keep'))
    // Kept at «Hauptsitz» already: only «Filiale» is offered.
    await waitFor(() => expect((screen.getByRole('textbox', { name: (n) => n.startsWith(t('parts.dialog.location')) }) as HTMLInputElement).value).toBe('Filiale'))
    await user.click(screen.getByRole('button', { name: t('parts.articles.actions.keep') }))
    expect(screen.getByText(t('parts.dialog.required'))).toBeTruthy()
    expect(backend.callsTo(/stock-keeping$/, 'PUT')).toHaveLength(0)
    await user.type(field(t('parts.dialog.storagePlace')), 'F-12')
    await user.click(screen.getByRole('button', { name: t('parts.articles.actions.keep') }))
    await waitFor(() => expect(backend.callsTo(/stock-keeping$/, 'PUT')).toHaveLength(1))
    const [put] = backend.callsTo(/stock-keeping$/, 'PUT')
    expect(put.headers.get('If-Match')).toBe('3')
    expect(put.body).toEqual({
      locations: [{ locationId: 'location-2', storagePlace: 'F-12', minimum: null, target: null, preferredSupplierContactId: 'contact-9' }],
    })
  })

  // KAN-1797: «0.5» pieces became 5.
  it.each(['minimum', 'target'] as const)('«0.5» as the %s of an article counted in pieces stands as typed and is refused', async (key) => {
    const user = userEvent.setup()
    const backend = install(article({ unitTakesDecimals: false }))
    renderPage()
    await openMenu(user)
    await user.click(await menuItem('parts.articles.actions.keep'))
    await waitFor(() => expect((screen.getByRole('textbox', { name: (n) => n.startsWith(t('parts.dialog.location')) }) as HTMLInputElement).value).toBe('Filiale'))
    await user.type(field(t('parts.dialog.storagePlace')), 'F-12')
    const quantity = field(t(`parts.dialog.${key}`))
    expect(await keyByKey(user, quantity, '0.5')).toEqual(['0', '0.', '0.5'])
    await user.click(screen.getByRole('button', { name: t('parts.articles.actions.keep') }))
    expect(await screen.findByText('Nur ganze Zahlen')).toBeInTheDocument()
    expect(quantity).toHaveValue('0.5')
    expect(backend.callsTo(/stock-keeping$/, 'PUT')).toHaveLength(0)

    await keyByKey(user, quantity, '5')
    await user.click(screen.getByRole('button', { name: t('parts.articles.actions.keep') }))
    await waitFor(() => expect(backend.callsTo(/stock-keeping$/, 'PUT')).toHaveLength(1))
    expect(backend.callsTo(/stock-keeping$/, 'PUT')[0].body).toMatchObject({ locations: [{ [key]: '5' }] })
  })

  it('an article «in the house» shows «Ins Lager nehmen» disabled with the reason (ruling 192)', async () => {
    const user = userEvent.setup()
    install(article({ kind: 'without_stock', inHouse: true, locations: [] }))
    renderPage('/parts/articles/article-1?dialog=keep')
    await screen.findByText('Motoröl 5W-30 Longlife')
    expect(screen.queryByText(t('parts.shelf.keepText', { number: 'OL-5W30-LL', name: 'Motoröl 5W-30 Longlife' }))).toBeNull()
    await openMenu(user)
    const item = await menuItem('parts.articles.actions.keep')
    expect(item.hasAttribute('disabled') || item.getAttribute('data-disabled') === 'true').toBe(true)
    expect(item.textContent).toContain(t('parts.shelf.inHouse'))
    // An article without stock keeping is not taken out of it.
    expect(screen.queryByRole('menuitem', { name: new RegExp(t('parts.articles.actions.takeOff')) })).toBeNull()
  })

  it('without the module Parts neither is offered, nor opened from the URL (ADR-258)', async () => {
    const user = userEvent.setup()
    install(article(), { entitlements: ALL_ENTITLEMENTS.filter((code) => code !== 'parts') })
    renderPage('/parts/articles/article-1?dialog=takeoff')
    await screen.findByText('Motoröl 5W-30 Longlife')
    expect(screen.queryByText(t('parts.shelf.takeOffTitle'))).toBeNull()
    await openMenu(user)
    await menuItem('parts.articles.actions.edit')
    expect(screen.queryByRole('menuitem', { name: new RegExp(t('parts.articles.actions.keep')) })).toBeNull()
    expect(screen.queryByRole('menuitem', { name: new RegExp(t('parts.articles.actions.takeOff')) })).toBeNull()
  })

  it('takes the article off the shelf at its one location, and says it is without stock keeping afterwards', async () => {
    const user = userEvent.setup()
    const backend = install(article())
    renderPage('/parts/articles/article-1?dialog=takeoff')
    expect(await screen.findByText(t('parts.shelf.withoutStockAfter'))).toBeTruthy()
    await user.click(screen.getByRole('button', { name: t('parts.articles.actions.takeOff') }))
    await waitFor(() => expect(backend.callsTo(/stock-keeping\/location-1$/, 'DELETE')).toHaveLength(1))
    expect(backend.callsTo(/stock-keeping\/location-1$/, 'DELETE')[0].headers.get('If-Match')).toBe('3')
  })

  it('kept at every active location: the dialog says so, and its button closes it', async () => {
    const user = userEvent.setup()
    const second = location({ locationId: 'location-2', locationName: 'Filiale', shelf: { ...location().shelf!, storagePlace: 'F-1' } })
    const backend = install(article({ locations: [location(), second] }))
    renderPage('/parts/articles/article-1?dialog=keep')
    expect(await screen.findByText(t('parts.shelf.keptEverywhere'))).toBeTruthy()
    // One action button: nothing to keep it at, nothing to cancel. The dialog's own X is
    // named «Schliessen» too since KAN-946 (every dialog names its close button).
    expect(screen.queryByRole('button', { name: t('common.cancel') })).toBeNull()
    expect(screen.queryByRole('button', { name: t('parts.articles.actions.keep') })).toBeNull()
    const closeButtons = screen.getAllByRole('button', { name: t('parts.shelf.close') })
    const actions = closeButtons.filter((button) => !button.classList.contains('mantine-Modal-close'))
    expect(actions).toHaveLength(1)
    await user.click(actions[0])
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('article-1'))
    expect(backend.callsTo(/stock-keeping$/, 'PUT')).toHaveLength(0)
  })

  it('the locations could not be read: said, with «Neu laden» that reads them again, and one button', async () => {
    const user = userEvent.setup()
    let fail = true
    const backend = install(article({ kind: 'without_stock', locations: [] }), {
      locations: () => (fail ? status(500, { error: { code: 'internal', message: 'down' } }) : { items: [{ id: 'location-1', name: 'Hauptsitz' }] }),
    })
    renderPage('/parts/articles/article-1?dialog=keep')
    expect(await screen.findByText(t('parts.dialog.locationsError'))).toBeTruthy()
    expect(screen.queryByRole('button', { name: t('common.cancel') })).toBeNull()
    fail = false
    const reads = backend.callsTo(/\/locations$/, 'GET').length
    await user.click(screen.getByRole('button', { name: t('parts.article.reload') }))
    await waitFor(() => expect(backend.callsTo(/\/locations$/, 'GET').length).toBeGreaterThan(reads))
    expect(await screen.findByRole('button', { name: t('parts.articles.actions.keep') })).toBeTruthy()
  })

  it('a proposed supplier no longer among the suppliers is said, not shown, not sent', async () => {
    const user = userEvent.setup()
    const backend = install(
      article({ kind: 'without_stock', locations: [], supplierNumbers: [{ supplierContactId: 'contact-7', supplierName: 'Alt AG', number: 'A-1' }] }),
    )
    renderPage('/parts/articles/article-1?dialog=keep')
    expect(await screen.findByText(t('parts.shelf.proposalNotListed'))).toBeTruthy()
    await user.type(field(t('parts.dialog.storagePlace')), 'R-9')
    await user.click(screen.getByRole('button', { name: t('parts.articles.actions.keep') }))
    await waitFor(() => expect(backend.callsTo(/stock-keeping$/, 'PUT')).toHaveLength(1))
    expect((backend.callsTo(/stock-keeping$/, 'PUT')[0].body as { locations: { preferredSupplierContactId: unknown }[] }).locations[0].preferredSupplierContactId).toBeNull()
  })

  it('without the module Parts «Ins Lager nehmen» does not open from the URL either', async () => {
    install(article({ kind: 'without_stock', locations: [] }), { entitlements: ALL_ENTITLEMENTS.filter((code) => code !== 'parts') })
    renderPage('/parts/articles/article-1?dialog=keep')
    await screen.findByText('Motoröl 5W-30 Longlife')
    expect(screen.queryByText(t('parts.shelf.keepTitle'))).toBeNull()
  })

  it('kept at two locations: one of them is chosen and only it is taken off', async () => {
    const user = userEvent.setup()
    const second = location({ locationId: 'location-2', locationName: 'Filiale', shelf: { ...location().shelf!, storagePlace: 'F-1' } })
    const backend = install(article({ locations: [location(), second] }))
    renderPage('/parts/articles/article-1?dialog=takeoff')
    await user.click(await screen.findByRole('textbox', { name: (n) => n.startsWith(t('parts.dialog.location')) }))
    await user.click(await screen.findByRole('option', { name: 'Filiale' }))
    expect(screen.getByText(t('parts.shelf.takeOffText', { number: 'OL-5W30-LL', name: 'Motoröl 5W-30 Longlife', location: 'Filiale', place: 'F-1' }))).toBeTruthy()
    // Still kept at the other: not «without stock keeping afterwards».
    expect(screen.queryByText(t('parts.shelf.withoutStockAfter'))).toBeNull()
    await user.click(screen.getByRole('button', { name: t('parts.articles.actions.takeOff') }))
    await waitFor(() => expect(backend.callsTo(/stock-keeping\/location-2$/, 'DELETE')).toHaveLength(1))
  })

  it('kept at two locations: «An allen Standorten» takes it off every shelf', async () => {
    const user = userEvent.setup()
    const second = location({ locationId: 'location-2', locationName: 'Filiale', shelf: { ...location().shelf!, storagePlace: 'F-1' } })
    const backend = install(article({ locations: [location(), second] }))
    renderPage('/parts/articles/article-1?dialog=takeoff')
    expect(await screen.findByText(t('parts.shelf.takeOffAllText', { number: 'OL-5W30-LL', name: 'Motoröl 5W-30 Longlife' }))).toBeTruthy()
    await user.click(screen.getByRole('button', { name: t('parts.articles.actions.takeOff') }))
    await waitFor(() => expect(backend.callsTo(/stock-keeping$/, 'DELETE')).toHaveLength(1))
  })
})

describe('«Zusammenführen» (KAN-963, T3; ruling 205)', () => {
  const choose = async (user: ReturnType<typeof userEvent.setup>) => {
    await user.type(await screen.findByRole('textbox', { name: t('parts.choose.searchLabel') }), 'neu')
    await user.click(await screen.findByText('Motoröl 5W-30 neu'))
    await screen.findByText(t('parts.merge.stays'))
  }

  it('this article stays: the other is merged into it, both versions as read', async () => {
    const user = userEvent.setup()
    const backend = install(article())
    renderPage('/parts/articles/article-1?dialog=merge')
    await choose(user)
    expect(screen.getByText(t('parts.merge.explain', { goes: 'OL-5W30-NEU' }))).toBeTruthy()
    await waitFor(() => expect(backend.callsTo(new RegExp(`${BASE}/article-5$`), 'GET')).toHaveLength(1))
    await user.click(screen.getByRole('button', { name: t('parts.articles.actions.merge') }))
    await waitFor(() => expect(backend.callsTo(/merge$/, 'POST')).toHaveLength(1))
    const [call] = backend.callsTo(/merge$/, 'POST')
    expect(call.pathname).toMatch(/articles\/article-1\/merge$/)
    expect(call.headers.get('If-Match')).toBe('3')
    expect(call.body).toEqual({ articleId: 'article-5', articleVersion: 7 })
  })

  it('the other stays: this one is merged into it, and its page is shown', async () => {
    const user = userEvent.setup()
    const backend = install(article(), { merge: () => article({ ...OTHER, version: 8 }) })
    renderPage('/parts/articles/article-1?dialog=merge')
    await choose(user)
    await user.click(screen.getByRole('radio', { name: 'OL-5W30-NEU · Motoröl 5W-30 neu' }))
    await waitFor(() => expect(backend.callsTo(new RegExp(`${BASE}/article-5$`), 'GET').length).toBeGreaterThan(0))
    await user.click(screen.getByRole('button', { name: t('parts.articles.actions.merge') }))
    await waitFor(() => expect(backend.callsTo(/merge$/, 'POST')).toHaveLength(1))
    const [call] = backend.callsTo(/merge$/, 'POST')
    expect(call.pathname).toMatch(/articles\/article-5\/merge$/)
    expect(call.headers.get('If-Match')).toBe('7')
    expect(call.body).toEqual({ articleId: 'article-1', articleVersion: 3 })
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('article-5'))
  })

  it('a refused merge (different units) is said in its sentence, and the dialog stays', async () => {
    const user = userEvent.setup()
    install(article(), {
      merge: () =>
        status(409, { error: { code: 'conflict', message: 'units', details: { reason: 'parts_article_merge_units_differ', unit: 'l', otherUnit: 'Stk' } } }),
    })
    renderPage('/parts/articles/article-1?dialog=merge')
    await choose(user)
    await user.click(screen.getByRole('button', { name: t('parts.articles.actions.merge') }))
    expect(await screen.findByText(t('apiRefusal.reasons.parts_article_merge_units_differ', { unit: 'l', otherUnit: 'Stk' }))).toBeTruthy()
    expect(screen.getByText(t('parts.merge.stays'))).toBeTruthy()
  })

  it('a stale version is said with «Neu laden», which reads both articles again and keeps the choice', async () => {
    const user = userEvent.setup()
    const backend = install(article(), { merge: () => status(409, { error: { code: 'conflict', message: 'stale', details: { currentVersion: 9 } } }) })
    renderPage('/parts/articles/article-1?dialog=merge')
    await choose(user)
    await user.click(screen.getByRole('radio', { name: 'OL-5W30-NEU · Motoröl 5W-30 neu' }))
    await user.click(screen.getByRole('button', { name: t('parts.articles.actions.merge') }))
    const reload = await screen.findByRole('button', { name: t('parts.article.reload') })
    const otherReads = backend.callsTo(new RegExp(`${BASE}/article-5$`), 'GET').length
    const ownReads = backend.callsTo(ARTICLE, 'GET').length
    await user.click(reload)
    await waitFor(() => expect(backend.callsTo(new RegExp(`${BASE}/article-5$`), 'GET').length).toBe(otherReads + 1))
    await waitFor(() => expect(backend.callsTo(ARTICLE, 'GET').length).toBe(ownReads + 1))
    expect((screen.getByRole('radio', { name: 'OL-5W30-NEU · Motoröl 5W-30 neu' }) as HTMLInputElement).checked).toBe(true)
  })
})
