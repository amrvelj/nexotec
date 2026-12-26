// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, readerSession, status } from '../../../test/fakeBackend'
import { WithoutOrderListPage } from './WithoutOrderListPage'
import { DEALERSHIP } from '../test/articleFixtures'

// KAN-1006 PR-2 (T11): «Teile ohne Auftrag» — what lies there, where it came from, its value, and
// «Abschreiben» with a reason (ruling 193; ruling 202: typed while the Betrieb keeps no reasons).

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
const LIST = new RegExp(`^/dealerships/${DEALERSHIP}/parts/without-order$`)
const WRITE_OFF = new RegExp(`^/dealerships/${DEALERSHIP}/parts/without-order/row-1/write-off$`)
const REASONS = new RegExp(`^/dealerships/${DEALERSHIP}/parts/reasons$`)

const row = (over: Record<string, unknown> = {}) => ({
  id: 'row-1',
  cause: 'surplus',
  articleId: 'article-1',
  articleNumber: 'ZK-BKR6E',
  articleName: 'Zündkerze BKR6E',
  unit: 'Stk',
  locationId: 'location-1',
  locationName: 'Hauptsitz Zürich',
  purchaseOrderId: 'po-1',
  purchaseOrderNumber: 'TB-2026-00007',
  supplierContactId: 'contact-9',
  supplierName: 'Teile Muster AG',
  cameWithOrderNumber: 'SA-2026-00042',
  quantity: '2.000',
  since: '2026-12-12T09:30:00Z',
  cost: { unitValue: '12.5000', value: '25.0000000' },
  ...over,
})

describe('the list «Teile ohne Auftrag» (KAN-1006, T11)', () => {
  it('shows each piece with its article, quantity, cause, purchase order, supplier and value', async () => {
    installFakeBackend([{ method: 'GET', match: LIST, handler: () => ({ items: [row()], writeOffReasonsListed: false }) }])
    renderWithProviders(<WithoutOrderListPage />, { route: '/parts/without-order' })
    expect(await screen.findByText('ZK-BKR6E')).toBeTruthy()
    expect(screen.getByText('Zündkerze BKR6E')).toBeTruthy()
    expect(screen.getByText('2 Stk')).toBeTruthy()
    expect(screen.getByText(t('parts.withoutOrder.cause.surplus'))).toBeTruthy()
    expect(screen.getByText('TB-2026-00007')).toBeTruthy()
    expect(screen.getByText('Teile Muster AG')).toBeTruthy()
    expect(screen.getByText('Hauptsitz Zürich')).toBeTruthy()
    expect(screen.getByText(/CHF\s*25\.00/)).toBeTruthy()
  })

  it('check 153: a reader without «see purchase prices» gets no cost, and the screen shows none', async () => {
    installFakeBackend([{ method: 'GET', match: LIST, handler: () => ({ items: [row({ cost: null })], writeOffReasonsListed: false }) }])
    renderWithProviders(<WithoutOrderListPage />, { route: '/parts/without-order' })
    expect(await screen.findByText('ZK-BKR6E')).toBeTruthy()
    expect(screen.queryByText(/CHF/)).toBeNull()
  })

  it('KAN-872: a reader of Werkstatt «ohne Preise» has no cost column at all', async () => {
    installFakeBackend([
      readerSession({ workshop: false }),
      { method: 'GET', match: LIST, handler: () => ({ items: [row({ cost: null })], writeOffReasonsListed: false }) },
    ])
    renderWithProviders(<WithoutOrderListPage />, { route: '/parts/without-order' })
    expect(await screen.findByText('ZK-BKR6E')).toBeTruthy()
    const headings = screen.getAllByRole('columnheader').map((h) => h.textContent)
    expect(headings).toContain(t('parts.withoutOrder.columns.quantity'))
    expect(headings).not.toContain(t('parts.withoutOrder.columns.value'))
    expect(headings).not.toContain(t('parts.withoutOrder.columns.unitValue'))
  })

  it('check 134: a piece that came without a price says «Kosten unbekannt», never CHF 0.00', async () => {
    installFakeBackend([
      { method: 'GET', match: LIST, handler: () => ({ items: [row({ cost: { unitValue: null, value: null } })], writeOffReasonsListed: false }) },
    ])
    renderWithProviders(<WithoutOrderListPage />, { route: '/parts/without-order' })
    expect(await screen.findByText(t('parts.withoutOrder.costUnknown'))).toBeTruthy()
    expect(screen.queryByText(/CHF\s*0\.00/)).toBeNull()
  })

  it('check 152: the technician, refused the list, sees the refusal and no price', async () => {
    installFakeBackend([{ method: 'GET', match: LIST, handler: () => status(403, { error: { code: 'forbidden', message: 'no' } }) }])
    renderWithProviders(<WithoutOrderListPage />, { route: '/parts/without-order' })
    expect(await screen.findByText(t('apiRefusal.forbidden'))).toBeTruthy()
    expect(screen.queryByText(/CHF/)).toBeNull()
  })

  it('«Abschreiben» asks for a reason first, then writes off with the typed reason and says the number', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([
      { method: 'GET', match: LIST, handler: () => ({ items: [row()], writeOffReasonsListed: false }) },
      {
        method: 'POST',
        match: WRITE_OFF,
        handler: () => ({ id: 'w-1', documentNumber: 'AS-2026-00001', quantity: '2.000', reason: 'Beschädigt', remaining: row({ quantity: '0.000' }) }),
      },
    ])
    renderWithProviders(<WithoutOrderListPage />, { route: '/parts/without-order' })
    await screen.findByText('ZK-BKR6E')
    await user.click(screen.getByRole('button', { name: t('common.rowActionsLabel') }))
    await user.click(await screen.findByRole('menuitem', { name: new RegExp(t('parts.withoutOrder.rowMenu.writeOff')) }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByLabelText(new RegExp(t('parts.withoutOrder.writeOff.quantity')))).toHaveProperty('value', '2')

    await user.click(within(dialog).getByRole('button', { name: t('parts.withoutOrder.writeOff.submit') }))
    expect(await within(dialog).findByText(t('parts.withoutOrder.writeOff.reasonMissing'))).toBeTruthy()
    expect(backend.callsTo(WRITE_OFF, 'POST')).toHaveLength(0)

    await user.type(within(dialog).getByLabelText(new RegExp(t('parts.withoutOrder.writeOff.reasonTyped'))), 'Beschädigt')
    await user.click(within(dialog).getByRole('button', { name: t('parts.withoutOrder.writeOff.submit') }))
    await waitFor(() => expect(backend.callsTo(WRITE_OFF, 'POST')).toHaveLength(1))
    expect(backend.callsTo(WRITE_OFF, 'POST')[0].body).toEqual({ quantity: '2', reasonText: 'Beschädigt' })
    expect(await screen.findByText(t('parts.withoutOrder.writeOff.done', { number: 'AS-2026-00001' }))).toBeTruthy()
  })

  it('ruling 202: once the Betrieb keeps write-off reasons, the dialog offers them to choose from', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      { method: 'GET', match: LIST, handler: () => ({ items: [row()], writeOffReasonsListed: true }) },
      { method: 'GET', match: REASONS, handler: () => ({ items: [{ id: 'reason-1', kind: 'write_off', name: 'Verloren', nameTranslations: {}, sortOrder: 0, version: 1, createdAt: '2026-12-01T00:00:00Z' }] }) },
    ])
    renderWithProviders(<WithoutOrderListPage />, { route: '/parts/without-order' })
    await screen.findByText('ZK-BKR6E')
    await user.click(screen.getByRole('button', { name: t('common.rowActionsLabel') }))
    await user.click(await screen.findByRole('menuitem', { name: new RegExp(t('parts.withoutOrder.rowMenu.writeOff')) }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).queryByText(t('parts.withoutOrder.writeOff.reasonTypedHint'))).toBeNull()
    expect(within(dialog).getByPlaceholderText(t('parts.withoutOrder.writeOff.reasonPick'))).toBeTruthy()
  })
})
