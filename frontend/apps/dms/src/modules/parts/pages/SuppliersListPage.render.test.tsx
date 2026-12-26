// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { Route, Routes, useLocation, useNavigate, useParams } from 'react-router-dom'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import type { FilterPredicate } from '@nexotec/ui-kit'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { SavedViewUrlProbe, expectViewInUrl, seedSavedView } from '../../../test/savedViewUrl'
import { installFakeBackend, status } from '../../../test/fakeBackend'
import { SuppliersListPage } from './SuppliersListPage'
import { expectRowMenuLinks } from '../../../test/rowMenuLink'
import { DEALERSHIP } from '../test/articleFixtures'

// KAN-963 (T14): the suppliers — the group's company contacts with the role «supplier» (ruling 199),
// our customer number there and «order by»: the data grid, read whole and sorted in the browser.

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
const SUPPLIERS = new RegExp(`^/dealerships/${DEALERSHIP}/parts/suppliers$`)

const supplier = (over: Record<string, unknown> = {}) => ({
  contactId: 'contact-9',
  name: 'Teile Muster AG',
  isSupplier: true,
  accountNumber: '104482',
  shopUrl: null,
  orderEmail: null,
  deliveryTimes: null,
  orderCutoff: 'Bis 11:00 für die Tour 14:00',
  returnDays: null,
  oldPartsReturnDays: null,
  version: 1,
  ...over,
})

function SupplierStandIn() {
  return <p>supplier page {useParams().contactId}{useLocation().search}</p>
}

function Where() {
  const navigate = useNavigate()
  return (
    <>
      <p data-testid="where">{`${useLocation().pathname}${useLocation().search}`}</p>
      <button type="button" onClick={() => navigate('/parts/suppliers?q=Beispiel')}>
        link with a search
      </button>
      <button type="button" onClick={() => navigate(-1)}>
        back
      </button>
    </>
  )
}

function renderList() {
  renderWithProviders(
    <Routes>
      <Route
        path="/parts/suppliers"
        element={
          <>
            <SuppliersListPage />
            <Where />
          </>
        }
      />
      <Route path="/parts/suppliers/:contactId" element={<SupplierStandIn />} />
    </Routes>,
    { route: '/parts/suppliers' },
  )
}

describe('the suppliers (KAN-963, T14)', () => {
  it('lists each supplier with our customer number and «order by», each row a link to him', async () => {
    installFakeBackend([
      {
        method: 'GET',
        match: SUPPLIERS,
        handler: () => ({
          items: [supplier(), supplier({ contactId: 'contact-8', name: 'Beispiel Autoteile AG', accountNumber: null, orderCutoff: null })],
          nextCursor: null,
          total: 2,
          totalIsEstimate: false,
        }),
      },
    ])
    renderList()
    expect(await screen.findByText('Teile Muster AG')).toBeTruthy()
    expect(screen.getByText('104482')).toBeTruthy()
    expect(screen.getByText('Bis 11:00 für die Tour 14:00')).toBeTruthy()
    expect(screen.getByText(t('parts.suppliers.note'))).toBeTruthy()
    // Sorted by name: «Beispiel» before «Teile».
    const names = screen.getAllByText(/Teile Muster AG|Beispiel Autoteile AG/).map((node) => node.textContent)
    expect(names).toEqual(['Beispiel Autoteile AG', 'Teile Muster AG'])
    // Each row is a link to the supplier (T15).
    const hrefs = [...document.querySelectorAll('a.dg-row-link')].map((link) => link.getAttribute('href'))
    expect(hrefs).toEqual(expect.arrayContaining(['/parts/suppliers/contact-8', '/parts/suppliers/contact-9']))
  })

  it('reads every page with the cursor the server gave (a short list, sorted in the browser)', async () => {
    const backend = installFakeBackend([
      {
        method: 'GET',
        match: SUPPLIERS,
        handler: (request: { params: URLSearchParams }) =>
          request.params.get('cursor') === 'c-2'
            ? { items: [supplier({ contactId: 'contact-8', name: 'Zweite Teile GmbH' })], nextCursor: null, total: 2, totalIsEstimate: false }
            : { items: [supplier()], nextCursor: 'c-2', total: 2, totalIsEstimate: false },
      },
    ])
    renderList()
    expect(await screen.findByText('Zweite Teile GmbH')).toBeTruthy()
    expect(screen.getByText('Teile Muster AG')).toBeTruthy()
    await waitFor(() => expect(backend.callsTo(SUPPLIERS, 'GET').map((call) => call.params.get('cursor'))).toEqual([null, 'c-2']))
  })

  it('the row menu opens the supplier, his edit and his contact (ADR-061)', async () => {
    const user = userEvent.setup()
    installFakeBackend([{ method: 'GET', match: SUPPLIERS, handler: () => ({ items: [supplier()], nextCursor: null, total: 1, totalIsEstimate: false }) }])
    renderList()
    await screen.findByText('Teile Muster AG')
    await user.click(screen.getByRole('button', { name: i18n.t('common.rowActionsLabel') }))
    await user.click(await screen.findByRole('menuitem', { name: new RegExp(t('parts.supplier.edit')) }))
    expect(await screen.findByText('supplier page contact-9?dialog=edit')).toBeTruthy()
  })

  it('says when no contact holds the role', async () => {
    installFakeBackend([{ method: 'GET', match: SUPPLIERS, handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }) }])
    renderList()
    expect(await screen.findByText(t('parts.suppliers.none'))).toBeTruthy()
  })

  it('check 152: the technician, refused the suppliers, sees no price', async () => {
    installFakeBackend([{ method: 'GET', match: SUPPLIERS, handler: () => status(403, { error: { code: 'forbidden', message: 'no' } }) }])
    renderList()
    // KAN-1078: the refusal is said as the app's refusal, not as a failed load, with no retry.
    expect(await screen.findByText(t('apiRefusal.forbidden'))).toBeTruthy()
    expect(screen.queryByText(t('parts.suppliers.loadError'))).toBeNull()
    expect(screen.queryByRole('button', { name: t('common.retry') })).toBeNull()
    expect(screen.queryByText(/CHF/)).toBeNull()
  })

  it('a failed read (not a refusal) still says the list could not be loaded and offers a retry (KAN-1078)', async () => {
    installFakeBackend([{ method: 'GET', match: SUPPLIERS, handler: () => status(500, { error: { code: 'internal_error', message: 'boom' } }) }])
    renderList()
    expect(await screen.findByText(t('parts.suppliers.loadError'))).toBeTruthy()
    expect(screen.getByRole('button', { name: t('common.retry') })).toBeTruthy()
  })

  it('every field is a column the column chooser can show; the search narrows the rows and lives in the URL', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      {
        method: 'GET',
        match: SUPPLIERS,
        handler: () => ({
          items: [supplier({ shopUrl: 'https://shop.teile-muster.example' }), supplier({ contactId: 'contact-8', name: 'Beispiel Autoteile AG', accountNumber: null })],
          nextCursor: null,
          total: 2,
          totalIsEstimate: false,
        }),
      },
    ])
    renderList()
    await screen.findByText('Teile Muster AG')
    // The shop is hidden by default and can be put on screen (ADR-060).
    expect(screen.queryByText('https://shop.teile-muster.example')).toBeNull()
    await user.click(screen.getByRole('button', { name: i18n.t('common.gridToolbar.view') }))
    await user.click(await screen.findByRole('checkbox', { name: t('parts.supplier.shopUrl') }))
    expect(await screen.findByText('https://shop.teile-muster.example')).toBeTruthy()
    await user.keyboard('{Escape}')
    await user.type(screen.getByPlaceholderText(t('parts.suppliers.searchPlaceholder')), '1044')
    await waitFor(() => expect(screen.queryByText('Beispiel Autoteile AG')).toBeNull())
    expect(screen.getByText('Teile Muster AG')).toBeTruthy()
    expect(screen.getByTestId('where').textContent).toBe('/parts/suppliers?q=1044')
  })

  it('the search box follows a link and the way back, not only what is typed (ADR-056)', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      {
        method: 'GET',
        match: SUPPLIERS,
        handler: () => ({
          items: [supplier(), supplier({ contactId: 'contact-8', name: 'Beispiel Autoteile AG', accountNumber: null })],
          nextCursor: null,
          total: 2,
          totalIsEstimate: false,
        }),
      },
    ])
    renderList()
    await screen.findByText('Teile Muster AG')
    const box = screen.getByPlaceholderText(t('parts.suppliers.searchPlaceholder')) as HTMLInputElement
    await user.click(screen.getByRole('button', { name: 'link with a search' }))
    await waitFor(() => expect(box.value).toBe('Beispiel'))
    await waitFor(() => expect(screen.queryByText('Teile Muster AG')).toBeNull())
    await user.click(screen.getByRole('button', { name: 'back' }))
    await waitFor(() => expect(box.value).toBe(''))
    expect(await screen.findByText('Teile Muster AG')).toBeTruthy()
    expect(screen.getByTestId('where').textContent).toBe('/parts/suppliers')
  })

  it('a filter in the URL narrows the list in the browser, every column filterable (KAN-1070)', async () => {
    installFakeBackend([
      {
        method: 'GET',
        match: SUPPLIERS,
        handler: () => ({
          items: [supplier(), supplier({ contactId: 'contact-8', name: 'Beispiel Autoteile AG', returnDays: 30 })],
          nextCursor: null,
          total: 2,
          totalIsEstimate: false,
        }),
      },
    ])
    const filters = encodeURIComponent(JSON.stringify([{ id: 'f1', fieldId: 'returnDays', type: 'number', condition: 'atLeast', value: 20 }]))
    renderWithProviders(
      <Routes>
        <Route path="/parts/suppliers" element={<SuppliersListPage />} />
      </Routes>,
      { route: `/parts/suppliers?filters=${filters}` },
    )
    expect(await screen.findByText('Beispiel Autoteile AG')).toBeTruthy()
    // «Teile Muster AG» has no return period: «mindestens 20 Tage» drops it.
    expect(screen.queryByText('Teile Muster AG')).toBeNull()
    // KAN-1207: a filter set makes the list the user's own: «Alle» is not the current tab, «Filter» counts it.
    expect(document.querySelector('[data-view-tab="all"]')).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByRole('button', { name: t('common.gridToolbar.filterWithCount', { count: 1 }) })).toBeTruthy()
  })
})

// KAN-1107: a saved view's sort and filters both reach the URL, over a sort it already held.
describe('the suppliers — applying a saved view (KAN-1107)', () => {
  it('puts both the view’s sort and its filters into the URL', async () => {
    const predicate: FilterPredicate = { id: 'p1', fieldId: 'name', type: 'text', condition: 'contains', value: 'Bosch' }
    seedSavedView('parts.suppliers', { id: 'v1', name: 'Meine Lieferanten', snapshot: { sort: [{ field: 'name', direction: 'desc' }], filters: [predicate] } })
    installFakeBackend([{ method: 'GET', match: SUPPLIERS, handler: () => ({ items: [supplier()], nextCursor: null, total: 1, totalIsEstimate: false }) }])
    renderWithProviders(
      <>
        <SavedViewUrlProbe />
        <SuppliersListPage />
      </>,
      { route: '/parts/suppliers?sort=customerNumber:asc' },
    )

    // KAN-1207: an own view is a tab of the toolbar line.
    await userEvent.setup().click(await screen.findByRole('button', { name: /^Meine Lieferanten/ }))
    await expectViewInUrl('name:desc', [predicate])
  })
})

// KAN-1181 (F6): «Aktuelle Ansicht speichern als …» saved the view, but the trigger kept «Alle …» and
// the new view stood unticked in the list — the page never applied what it had just saved. Every
// grid's save goes through `useSavedViews().saveView`, which now returns the id the page applies
// (`architecture/saved-view-is-applied.test.ts` holds every grid to it).
describe('the suppliers — saving the current view (KAN-1181)', () => {
  it('makes the just-saved view the current tab (KAN-1207: on the toolbar line)', async () => {
    installFakeBackend([
      { method: 'GET', match: SUPPLIERS, handler: () => ({ items: [supplier()], nextCursor: null, total: 1, totalIsEstimate: false }) },
      { method: 'PUT', match: /\/v1\/me\/preferences\/views:parts\.suppliers$/, handler: () => ({ payload: {} }) },
    ])
    renderList()
    const user = userEvent.setup()

    await screen.findByText('Teile Muster AG')
    await user.click(screen.getByRole('button', { name: new RegExp(t('common.viewsAndFilters.confirmSaveView')) }))
    await user.type(await screen.findByPlaceholderText(t('common.viewsAndFilters.savePlaceholder')), 'Meine Lieferanten{Enter}')

    await waitFor(() => expect(screen.getByRole('button', { name: /^Meine Lieferanten/ })).toHaveAttribute('aria-pressed', 'true'))
    expect(document.querySelector('[data-view-tab="all"]')).toHaveAttribute('aria-pressed', 'false')
  })
})

describe('the suppliers — the row menu (FR-UI-05, KAN-947)', () => {
  it('holds «Öffnen», then «In neuem Tab öffnen» and «Link kopieren», then «Kontakt öffnen»; the new tab opens the supplier', async () => {
    const user = userEvent.setup()
    installFakeBackend([{ method: 'GET', match: SUPPLIERS, handler: () => ({ items: [supplier()], nextCursor: null, total: 1, totalIsEstimate: false }) }])
    renderList()
    await screen.findByText('Teile Muster AG')
    await expectRowMenuLinks(
      user,
      screen.getByRole('button', { name: i18n.t('common.rowActionsLabel') }),
      [t('parts.supplier.open'), t('parts.supplier.openContact')],
      '/parts/suppliers/contact-9',
    )
  })
})
