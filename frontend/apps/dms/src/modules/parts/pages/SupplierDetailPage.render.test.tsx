// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { Route, Routes, useLocation, useParams } from 'react-router-dom'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import type { FilterPredicate } from '@nexotec/ui-kit'
import { beginningsLost, keyByKey } from '../../../test/keyByKey'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { SavedViewUrlProbe, expectViewInUrl, seedSavedView } from '../../../test/savedViewUrl'
import { ALL_ENTITLEMENTS, installFakeBackend, status } from '../../../test/fakeBackend'
import { SupplierDetailPage } from './SupplierDetailPage'
import gridSchemas from '../../../api/gridSchemas.json'
import { DEALERSHIP, GRID_SCHEMA_PATH, summary } from '../test/articleFixtures'
import { expectRowMenuLinks } from '../../../test/rowMenuLink'

// KAN-963 (T15): a supplier — what Parts keeps about him (ruling 204: the role parts and the manager
// change it, the others read), his articles, and the contact a click away.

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
const SUPPLIER = new RegExp(`^/dealerships/${DEALERSHIP}/parts/suppliers/contact-9$`)
const ARTICLES = new RegExp(`^/dealerships/${DEALERSHIP}/parts/articles$`)

const supplier = (over: Record<string, unknown> = {}) => ({
  contactId: 'contact-9',
  name: 'Teile Muster AG',
  isSupplier: true,
  accountNumber: '104482',
  shopUrl: 'https://shop.teile-muster.example',
  orderEmail: 'bestellung@teile-muster.example',
  deliveryTimes: 'Tour 14:00 und Tour 07:30',
  orderCutoff: 'Bis 11:00 für die Tour 14:00',
  returnDays: 14,
  oldPartsReturnDays: 30,
  version: 2,
  ...over,
})

function install(read: Record<string, unknown>, writable = ['parts_articles'], patch?: () => unknown, narrowed?: () => unknown) {
  return installFakeBackend([
    { method: 'GET', match: SUPPLIER, handler: () => read },
    { method: 'GET', match: GRID_SCHEMA_PATH, handler: () => gridSchemas['/v1/dealerships/{dealership_id}/parts/articles'] },
    { method: 'PATCH', match: SUPPLIER, handler: patch ?? (() => supplier({ version: 3 })) },
    {
      method: 'GET',
      match: ARTICLES,
      // A search narrows the read (the server's); the unnarrowed read holds both of his articles.
      handler: (req) =>
        narrowed && (req.params.get('q') || req.params.getAll('filter').length > 0)
          ? narrowed()
          : req.params.get('q')
          ? { items: [summary({ id: 'article-2', number: 'BB-V-1182', name: 'Bremsbeläge vorne' })], nextCursor: null, total: 1, totalIsEstimate: false }
          : { items: [summary(), summary({ id: 'article-2', number: 'BB-V-1182', name: 'Bremsbeläge vorne' })], nextCursor: null, total: 2, totalIsEstimate: false },
    },
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'user-1', dealershipId: DEALERSHIP, firstName: 'Pia', lastName: 'Teile', email: 'pt@example.ch', phone: null, role: 'parts',
          accessRoles: ['parts'], isDealerManager: false, employmentStatus: 'active', authIdentityId: 'auth-1', status: 'active', version: 1,
          createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z' },
        activeDealership: { id: DEALERSHIP, legalName: 'Garage Muster AG', status: 'active' },
        memberships: [{ id: DEALERSHIP, legalName: 'Garage Muster AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: writable,
      }),
    },
  ])
}

function Where() {
  return <p data-testid="where">{`${useLocation().pathname}${useLocation().search}`}</p>
}
function ContactStandIn() {
  return <p>contact page {useParams().id}</p>
}

function renderPage(route = '/parts/suppliers/contact-9') {
  renderWithProviders(
    <Routes>
      <Route
        path="/parts/suppliers/:contactId"
        element={
          <>
            <SupplierDetailPage />
            <Where />
          </>
        }
      />
      <Route path="/contacts/:id" element={<ContactStandIn />} />
    </Routes>,
    { route },
  )
}

const field = (label: string) => screen.getByRole('textbox', { name: (name) => name === label || name.startsWith(`${label} `) })

describe('the supplier (KAN-963, T15)', () => {
  it('shows what Parts keeps about him, the shop opening in a new tab', async () => {
    install(supplier())
    renderPage()
    expect(await screen.findByText('Teile Muster AG')).toBeTruthy()
    expect(screen.getByText(t('parts.supplier.accountNumberInline', { number: '104482' }))).toBeTruthy()
    const shop = screen.getByRole('link', { name: 'https://shop.teile-muster.example' })
    expect(shop.getAttribute('target')).toBe('_blank')
    expect(screen.getByRole('link', { name: 'bestellung@teile-muster.example' }).getAttribute('href')).toBe('mailto:bestellung@teile-muster.example')
    expect(screen.getByText(t('parts.supplier.days', { count: 14 }))).toBeTruthy()
    expect(screen.getByText(t('parts.supplier.days', { count: 30 }))).toBeTruthy()
    expect(screen.getByText(t('parts.suppliers.note'))).toBeTruthy()
  })

  it('«Artikel» lists his articles, each opening its page, the tab in the URL', async () => {
    const user = userEvent.setup()
    const backend = install(supplier())
    renderPage()
    await user.click(await screen.findByRole('tab', { name: new RegExp(t('parts.supplier.tabs.articles')) }))
    expect(await screen.findByText('Bremsbeläge vorne')).toBeTruthy()
    expect(screen.getByTestId('where').textContent).toBe('/parts/suppliers/contact-9?tab=articles')
    const reads = backend.callsTo(ARTICLES, 'GET')
    expect(reads.every((call) => call.params.get('supplierContactId') === 'contact-9')).toBe(true)
    // The grid sorts on the server, by number unless the user chose otherwise.
    expect(reads.some((call) => call.params.get('sort') === 'number:asc')).toBe(true)
    const hrefs = [...document.querySelectorAll('a.dg-row-link')].map((link) => link.getAttribute('href'))
    expect(hrefs).toEqual(expect.arrayContaining(['/parts/articles/article-2']))
    // Check 153 at T15: the articles' grid shows no price, to anyone.
    expect(screen.queryByText(/CHF/)).toBeNull()
  })

  it('«Bearbeiten» sends only what changed, with the version shown; nothing changed says so', async () => {
    const user = userEvent.setup()
    const backend = install(supplier())
    renderPage()
    await user.click(await screen.findByRole('button', { name: t('parts.supplier.edit') }))
    await user.click(await screen.findByRole('button', { name: t('common.save') }))
    expect(await screen.findByText(t('common.noChanges'))).toBeTruthy()
    expect(backend.callsTo(SUPPLIER, 'PATCH')).toHaveLength(0)
    const cutoff = field(t('parts.supplier.orderCutoff'))
    await user.clear(cutoff)
    await user.type(cutoff, 'Bis 10:00')
    const days = screen.getByRole('textbox', { name: t('parts.supplier.returnDays') })
    await user.clear(days)
    await user.type(days, '21')
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    await waitFor(() => expect(backend.callsTo(SUPPLIER, 'PATCH')).toHaveLength(1))
    const [call] = backend.callsTo(SUPPLIER, 'PATCH')
    expect(call.headers.get('If-Match')).toBe('2')
    expect(call.body).toEqual({ orderCutoff: 'Bis 10:00', returnDays: 21 })
  })

  it.each(['returnDays', 'oldPartsReturnDays'] as const)('«%s» keeps what is typed; a fraction and a lone «-» are refused, not read as another figure (KAN-1652)', async (name) => {
    const user = userEvent.setup()
    const backend = install(supplier())
    renderPage()
    await user.click(await screen.findByRole('button', { name: t('parts.supplier.edit') }))
    const days = await screen.findByRole('textbox', { name: t(`parts.supplier.${name}`) })
    expect(await beginningsLost(user, days)).toEqual([])
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    expect(await screen.findByText(t('common.notYetANumber'))).toBeTruthy()
    // A fraction inside the field's bounds (1 to 3650, KAN-1810): refused as a fraction, kept as typed.
    expect(await keyByKey(user, days, '1.5')).toEqual(['1', '1.', '1.5'])
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    expect(await screen.findByText(t('common.wholeNumber'))).toBeTruthy()
    expect(backend.callsTo(SUPPLIER, 'PATCH')).toHaveLength(0)
  })

  it.each(['returnDays', 'oldPartsReturnDays'] as const)('«%s» 0.5 is below its bounds and says so (KAN-1810)', async (name) => {
    const user = userEvent.setup()
    const backend = install(supplier())
    renderPage()
    await user.click(await screen.findByRole('button', { name: t('parts.supplier.edit') }))
    const days = await screen.findByRole('textbox', { name: t(`parts.supplier.${name}`) })
    await user.clear(days)
    expect(await keyByKey(user, days, '0.5')).toEqual(['0', '0.', '0.5'])
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    expect(await screen.findByText("Muss zwischen 1 und 3'650 liegen")).toBeTruthy()
    expect(days).toHaveValue('0.5')
    expect(backend.callsTo(SUPPLIER, 'PATCH')).toHaveLength(0)
  })

  it('Parts keeping nothing yet: the first save carries If-Match 0', async () => {
    const user = userEvent.setup()
    const empty = supplier({ accountNumber: null, shopUrl: null, orderEmail: null, deliveryTimes: null, orderCutoff: null, returnDays: null, oldPartsReturnDays: null, version: 0 })
    const backend = install(empty)
    renderPage('/parts/suppliers/contact-9?dialog=edit')
    await user.type(await screen.findByRole('textbox', { name: t('parts.supplier.accountNumber') }), 'K-1')
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    await waitFor(() => expect(backend.callsTo(SUPPLIER, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(SUPPLIER, 'PATCH')[0].headers.get('If-Match')).toBe('0')
    expect(backend.callsTo(SUPPLIER, 'PATCH')[0].body).toEqual({ accountNumber: 'K-1' })
  })

  it('a refusal is said in its sentence', async () => {
    const user = userEvent.setup()
    install(supplier(), ['parts_articles'], () =>
      status(409, { error: { code: 'conflict', message: 'role', details: { reason: 'parts_supplier_role_required' } } }),
    )
    renderPage('/parts/suppliers/contact-9?dialog=edit')
    const number = await screen.findByRole('textbox', { name: t('parts.supplier.accountNumber') })
    await user.clear(number)
    await user.type(number, 'K-2')
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    expect(await screen.findByText(t('apiRefusal.reasons.parts_supplier_role_required'))).toBeTruthy()
  })

  it('a reader who may not change it gets no «Bearbeiten», nor the dialog from the URL (ADR-104)', async () => {
    const user = userEvent.setup()
    install(supplier(), [])
    renderPage('/parts/suppliers/contact-9?dialog=edit')
    await screen.findByText('Teile Muster AG')
    expect(screen.queryByRole('button', { name: t('parts.supplier.edit') })).toBeNull()
    expect(screen.queryByRole('button', { name: t('common.save') })).toBeNull()
    await user.click(screen.getByRole('button', { name: t('common.moreActions') }))
    expect(screen.queryByRole('menuitem', { name: new RegExp(t('parts.supplier.edit')) })).toBeNull()
    await user.click(await screen.findByRole('menuitem', { name: new RegExp(t('parts.supplier.openContact')) }))
    expect(await screen.findByText('contact page contact-9')).toBeTruthy()
  })

  it('a contact that lost the role is read only: said, and the edit disabled with the reason', async () => {
    const user = userEvent.setup()
    install(supplier({ isSupplier: false }))
    renderPage()
    expect(await screen.findByText(t('parts.supplier.notSupplierBadge'))).toBeTruthy()
    // Its state, not the role's right: the alternative action shows, disabled (ADR-061).
    expect((screen.getByRole('button', { name: t('parts.supplier.edit') }) as HTMLButtonElement).disabled).toBe(true)
    await user.click(screen.getByRole('button', { name: t('common.moreActions') }))
    const item = await screen.findByRole('menuitem', { name: new RegExp(t('parts.supplier.edit')) })
    expect(item.hasAttribute('disabled') || item.getAttribute('data-disabled') === 'true').toBe(true)
  })

  it('a malformed shop address is said beside the field, nothing sent', async () => {
    const user = userEvent.setup()
    const backend = install(supplier())
    renderPage('/parts/suppliers/contact-9?dialog=edit')
    const shop = await screen.findByRole('textbox', { name: t('parts.supplier.shopUrl') })
    await user.clear(shop)
    await user.type(shop, 'www.shop.ch')
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    expect(screen.getByText(t('parts.supplier.invalid.shopUrl'))).toBeTruthy()
    expect(backend.callsTo(SUPPLIER, 'PATCH')).toHaveLength(0)
  })

  it('a field the server refuses as malformed is said beside it', async () => {
    const user = userEvent.setup()
    install(supplier(), ['parts_articles'], () =>
      status(422, { error: { code: 'validation_error', message: 'invalid', details: { errors: [{ loc: ['body', 'orderEmail'], msg: 'bad', type: 'value_error' }] } } }),
    )
    renderPage('/parts/suppliers/contact-9?dialog=edit')
    const mail = await screen.findByRole('textbox', { name: t('parts.supplier.orderEmail') })
    await user.clear(mail)
    await user.type(mail, 'neu@teile-muster.example')
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    expect(await screen.findByText(t('parts.supplier.invalid.orderEmail'))).toBeTruthy()
  })

  it('a stale version is said with «Neu laden», which reads the supplier again', async () => {
    const user = userEvent.setup()
    const backend = install(supplier(), ['parts_articles'], () =>
      status(409, { error: { code: 'conflict', message: 'stale', details: { currentVersion: 5 } } }),
    )
    renderPage('/parts/suppliers/contact-9?dialog=edit')
    const number = await screen.findByRole('textbox', { name: t('parts.supplier.accountNumber') })
    await user.clear(number)
    await user.type(number, 'K-3')
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    const reads = backend.callsTo(SUPPLIER, 'GET').length
    await user.click(await screen.findByRole('button', { name: t('parts.article.reload') }))
    await waitFor(() => expect(backend.callsTo(SUPPLIER, 'GET').length).toBe(reads + 1))
  })

  it('check 152: the technician, refused the supplier, sees no price', async () => {
    installFakeBackend([{ method: 'GET', match: SUPPLIER, handler: () => status(403, { error: { code: 'forbidden', message: 'no' } }) }])
    renderPage()
    expect(await screen.findByText(t('parts.supplier.loadError'))).toBeTruthy()
    expect(screen.queryByText(/CHF/)).toBeNull()
  })

  it('«Artikel» is on the toolbar line — «Ansicht» with the columns, the server\'s search, the search in the URL (KAN-1207)', async () => {
    const user = userEvent.setup()
    const backend = install(supplier())
    renderPage('/parts/suppliers/contact-9?tab=articles')
    await screen.findByText('Bremsbeläge vorne')
    expect(screen.getByRole('button', { name: i18n.t('common.gridToolbar.view') })).toBeTruthy()
    await user.type(screen.getByPlaceholderText(t('parts.articles.searchPlaceholder')), 'brems')
    await waitFor(() => expect(backend.callsTo(ARTICLES, 'GET').some((call) => call.params.get('q') === 'brems')).toBe(true))
    expect(backend.callsTo(ARTICLES, 'GET').filter((call) => call.params.get('q') === 'brems').every((call) => call.params.get('supplierContactId') === 'contact-9')).toBe(true)
    await waitFor(() => expect(screen.getByTestId('where').textContent).toContain('articlesQ=brems'))
  })

  it('«Artikel» sends T2\'s filters from the URL; «Filter» counts them, «Alle» is no longer current (KAN-1070, KAN-1207)', async () => {
    const backend = install(supplier())
    const filters = encodeURIComponent(JSON.stringify([{ id: 'f1', fieldId: 'name', type: 'text', condition: 'contains', value: 'brems' }]))
    renderPage(`/parts/suppliers/contact-9?tab=articles&articlesFilters=${filters}`)
    await screen.findByText('Bremsbeläge vorne')
    await waitFor(() =>
      expect(backend.callsTo(ARTICLES, 'GET').some((call) => call.params.getAll('filter').includes('name:contains:brems'))).toBe(true),
    )
    const filtered = backend.callsTo(ARTICLES, 'GET').filter((call) => call.params.getAll('filter').length > 0)
    expect(filtered.every((call) => call.params.get('supplierContactId') === 'contact-9')).toBe(true)
    expect(screen.getByRole('button', { name: t('common.gridToolbar.filterWithCount', { count: 1 }) })).toBeTruthy()
    expect(document.querySelector('[data-view-tab="all"]')).toHaveAttribute('aria-pressed', 'false')
  })

  it('«Alle» counts his articles, whatever the search: the count of the last unnarrowed read stays (KAN-1207)', async () => {
    const user = userEvent.setup()
    install(supplier())
    renderPage('/parts/suppliers/contact-9?tab=articles')
    await screen.findByText('Bremsbeläge vorne')
    const all = () => document.querySelector('[data-view-tab="all"]')
    await waitFor(() => expect(all()).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label: t('parts.supplier.views.all'), shown: '2' })))
    await user.type(screen.getByPlaceholderText(t('parts.articles.searchPlaceholder')), 'brems')
    await waitFor(() => expect(screen.getByTestId('where').textContent).toContain('articlesQ=brems'))
    await waitFor(() => expect(screen.getAllByRole('row')).toHaveLength(2))
    expect(all()).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label: t('parts.supplier.views.all'), shown: '2' }))
  })

  it('a link opened already searched: «Alle» has the supplier\'s count at once, the record tab\'s figure (KAN-1207)', async () => {
    install(supplier())
    renderPage('/parts/suppliers/contact-9?tab=articles&articlesQ=brems')
    await screen.findByText('Bremsbeläge vorne')
    await waitFor(() =>
      expect(document.querySelector('[data-view-tab="all"]')).toHaveAttribute(
        'aria-label',
        t('common.gridToolbar.viewWithCount', { label: t('parts.supplier.views.all'), shown: '2' }),
      ),
    )
  })

  it('refresh reads the list and «Alle»\'s count again', async () => {
    const user = userEvent.setup()
    const backend = install(supplier())
    renderPage('/parts/suppliers/contact-9?tab=articles')
    await screen.findByText('Bremsbeläge vorne')
    const counts = () => backend.callsTo(ARTICLES, 'GET').filter((call) => call.params.get('limit') === '1').length
    const before = counts()
    await user.click(screen.getByRole('button', { name: t('common.refresh') }))
    await waitFor(() => expect(counts()).toBeGreaterThan(before))
  })

  it('a search that leaves nothing says so; «zurücksetzen» clears the search and the filters', async () => {
    const user = userEvent.setup()
    install(supplier(), undefined, undefined, () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }))
    const filters = encodeURIComponent(JSON.stringify([{ id: 'f1', fieldId: 'name', type: 'text', condition: 'contains', value: 'xyz' }]))
    renderPage(`/parts/suppliers/contact-9?tab=articles&articlesQ=xyz&articlesFilters=${filters}`)
    await user.click(await screen.findByRole('button', { name: t('parts.articles.emptyFilteredState.action') }))
    await waitFor(() => expect(screen.getByTestId('where').textContent).not.toContain('articlesQ='))
    expect(screen.getByTestId('where').textContent).not.toContain('articlesFilters=')
  })

  it('«Artikel» neither sends nor shows a filter the schema does not offer (ADR-102)', async () => {
    const backend = install(supplier())
    const filters = encodeURIComponent(JSON.stringify([{ id: 'f1', fieldId: 'noSuchField', type: 'text', condition: 'contains', value: 'x' }]))
    renderPage(`/parts/suppliers/contact-9?tab=articles&articlesFilters=${filters}`)
    await screen.findByText('Bremsbeläge vorne')
    expect(backend.callsTo(ARTICLES, 'GET').every((call) => call.params.getAll('filter').length === 0)).toBe(true)
  })
})

// KAN-1107: the supplier's articles grid — a saved view's sort and filters both reach the URL
// (its own parameters, `articlesSort` and `articlesFilters`), over a sort it already held.
describe('the supplier’s articles — applying a saved view (KAN-1107)', () => {
  it('puts both the view’s sort and its filters into the URL', async () => {
    const predicate: FilterPredicate = { id: 'p1', fieldId: 'kind', type: 'select', condition: 'is', value: 'with_stock' }
    seedSavedView('parts.supplier.articles', { id: 'v1', name: 'Seine Lagerartikel', snapshot: { sort: [{ field: 'name', direction: 'desc' }], filters: [predicate] } })
    install(supplier())
    renderWithProviders(
      <Routes>
        <Route
          path="/parts/suppliers/:contactId"
          element={
            <>
              <SupplierDetailPage />
              <SavedViewUrlProbe />
            </>
          }
        />
      </Routes>,
      { route: '/parts/suppliers/contact-9?tab=articles&articlesSort=number:asc' },
    )

    // An own view is a tab on the toolbar line (KAN-1284): a click applies it.
    await userEvent.setup().click(await screen.findByRole('button', { name: /^Seine Lagerartikel/ }))
    await expectViewInUrl('name:desc', [predicate], { sort: 'articlesSort', filters: 'articlesFilters' })
  })
})

describe('the supplier — his articles\' row menu (FR-UI-05, KAN-947)', () => {
  it('holds «Öffnen», «In neuem Tab öffnen» and «Link kopieren»; the new tab opens the article', async () => {
    const user = userEvent.setup()
    install(supplier())
    renderPage('/parts/suppliers/contact-9?tab=articles')
    await screen.findByText('Bremsbeläge vorne')
    const [menuButton] = screen.getAllByRole('button', { name: i18n.t('common.rowActionsLabel') })
    await expectRowMenuLinks(user, menuButton, [t('parts.articles.actions.open')], '/parts/articles/article-1')
  })
})
