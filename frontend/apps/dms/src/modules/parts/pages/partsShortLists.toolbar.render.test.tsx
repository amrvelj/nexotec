// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { seedSavedView } from '../../../test/savedViewUrl'
import { SuppliersListPage } from './SuppliersListPage'
import { WithoutOrderListPage } from './WithoutOrderListPage'
import { DEALERSHIP } from '../test/articleFixtures'

// KAN-1207 (UIR-04, ADR-377): the two short parts lists, read whole and filtered in the browser (ADR-338),
// on the toolbar line — one standard tab «Alle» counting what the list holds, the user's own views after
// it, every field filtering from its heading.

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
const all = () => document.querySelector<HTMLElement>('[data-view-tab="all"]')!

const supplier = (contactId: string, name: string) => ({
  contactId, name, isSupplier: true, accountNumber: '104482', shopUrl: null, orderEmail: null, deliveryTimes: null,
  orderCutoff: null, returnDays: null, oldPartsReturnDays: null, version: 1,
})
const part = (id: string, articleNumber: string, supplierName: string) => ({
  id, cause: 'surplus', articleId: 'article-1', articleNumber, articleName: 'Zündkerze', unit: 'Stk', locationId: 'location-1',
  locationName: 'Hauptsitz', purchaseOrderId: 'po-1', purchaseOrderNumber: 'TB-2026-00007', supplierContactId: 'contact-9',
  supplierName, cameWithOrderNumber: null, quantity: '2.000', since: '2026-12-12T09:30:00Z', cost: null,
})

function serveSuppliers() {
  installFakeBackend([
    {
      method: 'GET',
      match: new RegExp(`^/dealerships/${DEALERSHIP}/parts/suppliers$`),
      handler: () => ({ items: [supplier('c-1', 'Teile Muster AG'), supplier('c-2', 'Beispiel Autoteile AG')], nextCursor: null, total: 2, totalIsEstimate: false }),
    },
  ])
}
function serveParts() {
  installFakeBackend([
    {
      method: 'GET',
      match: new RegExp(`^/dealerships/${DEALERSHIP}/parts/without-order$`),
      handler: () => ({ items: [part('row-1', 'ZK-BKR6E', 'Teile Muster AG'), part('row-2', 'OL-5W30', 'Beispiel Autoteile AG'), part('row-3', 'FI-AIR', 'Teile Muster AG')], writeOffReasonsListed: false }),
    },
  ])
}

afterEach(() => window.localStorage.clear())

describe.each([
  ['suppliers (T14)', () => <SuppliersListPage />, '/parts/suppliers', serveSuppliers, 'Teile Muster AG', 'Beispiel Autoteile AG', 2, 'parts.suppliers.views.all', 'parts.suppliers.columns.name', 'parts.suppliers'],
  ['parts without an order (T11)', () => <WithoutOrderListPage />, '/parts/without-order', serveParts, 'ZK-BKR6E', 'OL-5W30', 3, 'parts.withoutOrder.views.all', 'parts.withoutOrder.columns.article', 'parts.withoutOrder'],
] as const)('the %s on the toolbar line (KAN-1207)', (_name, ui, route, serve, firstRow, otherRow, count, allKey, columnKey, gridKey) => {
  it('one standard tab «Alle» with what the list holds, current while no filter is set; the old panels are gone', async () => {
    serve()
    renderWithProviders(ui(), { route })
    await screen.findByText(firstRow)
    await waitFor(() => expect(all()).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label: t(allKey), shown: String(count) })))
    expect(all()).toHaveAttribute('aria-pressed', 'true')
    expect(screen.queryByRole('button', { name: new RegExp(t('common.columnPanel.trigger')) })).toBeNull()
    expect(screen.getByRole('button', { name: t('common.gridToolbar.view') })).toBeInTheDocument()
  })

  it('a filter from a heading narrows the rows in the browser; «Alle» is no longer current and clears it', async () => {
    const user = userEvent.setup()
    serve()
    renderWithProviders(ui(), { route })
    await screen.findByText(firstRow)

    await user.click(screen.getByRole('button', { name: t('common.gridFilter.headingOpen', { column: t(columnKey) }) }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByRole('textbox'), firstRow)
    // The rows narrow in the browser; «Alle» still counts what the list holds, whatever the filter.
    await waitFor(() => expect(screen.queryByText(otherRow)).toBeNull())
    expect(screen.getAllByText(firstRow).length).toBeGreaterThan(0)
    expect(all()).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label: t(allKey), shown: String(count) }))
    await waitFor(() => expect(all()).toHaveAttribute('aria-pressed', 'false'))
    expect(await screen.findByRole('button', { name: t('common.gridToolbar.filterWithCount', { count: 1 }) })).toBeInTheDocument()
    await user.keyboard('{Escape}')

    await user.click(all())
    await waitFor(() => expect(all()).toHaveAttribute('aria-pressed', 'true'))
    expect(await screen.findByText(otherRow)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: t('common.gridToolbar.filter') })).toBeInTheDocument()
  })

  it('an own view is a tab; one whose filter the grid does not offer is no tab\'s (ADR-102)', async () => {
    seedSavedView(gridKey, {
      id: 'v-1', name: 'Alt', snapshot: { filters: [{ id: 'p', fieldId: 'retired', type: 'text', condition: 'equals', value: 'x' }] },
    })
    const user = userEvent.setup()
    serve()
    renderWithProviders(ui(), { route })
    await screen.findByText(firstRow)

    await user.click(screen.getByRole('button', { name: /^Alt/ }))
    await waitFor(() =>
      expect(Array.from(document.querySelectorAll('[data-view-tab]')).filter((el) => el.getAttribute('aria-pressed') === 'true')).toEqual([]),
    )
  })
})
