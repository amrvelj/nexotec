// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useLocation } from 'react-router-dom'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, readerSession } from '../../../../test/fakeBackend'
import { useAuth } from '../../../../auth/AuthContext'
import type { LedgerEntryRead } from '../../../../api/types'
import { WagenbuchTab } from './WagenbuchTab'
import { buildWagenbuchFilterFields, filterWagenbuch } from './wagenbuchFilters'

// KAN-1207 (UIR-04, ADR-377): the Wagenbuch on the toolbar line — «Alle» with the entries' count, own views, «Filter»
// on every column, «Ansicht», refresh; no search. Read whole, it filters in the browser where it sorts (ADR-338), the
// filters in the URL as `wagenbuchFilters`; the result above stays the whole Wagenbuch's.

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

afterEach(() => {
  cleanup()
  window.localStorage.clear()
})

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const entry = (id: string, category: LedgerEntryRead['category'], direction: 'cost' | 'revenue', amount: string, occurredAt: string, isAuto = false) =>
  ({ id, stockItemId: 'st-1', category, direction, amount, occurredAt, sourceRef: '', isAuto, createdAt: occurredAt }) as LedgerEntryRead
const ENTRIES = [
  entry('l-1', 'einstandspreis', 'cost', '24500.00', '2026-11-02T09:00:00Z', true),
  entry('l-2', 'aufbereitung', 'cost', '480.00', '2026-11-20T09:00:00Z'),
  entry('l-3', 'zusatzerloes', 'revenue', '300.00', '2026-12-01T09:00:00Z'),
]

function LocationProbe() {
  return <span data-testid="location">{useLocation().search}</span>
}

/** Until the session is there no amount is drawn for anyone (KAN-872). */
function SessionProbe() {
  return useAuth().loading ? null : <span data-testid="session" />
}

async function render(route = '/stock/st-1?tab=wagenbuch', onRefresh?: () => void) {
  installFakeBackend([])
  renderWithProviders(
    <>
      <LocationProbe />
      <SessionProbe />
      <WagenbuchTab entries={ENTRIES} locale="de-CH" onRecordCost={async () => {}} canRecordCost={false} onRefresh={onRefresh} />
    </>,
    { route },
  )
  await screen.findByTestId('session')
}
const all = () => document.querySelector<HTMLElement>('[data-view-tab="all"]')!
const table = () => screen.getByRole('table', { name: t('stockDetail.tabs.wagenbuch') })
const result = () => screen.getByText(t('stockDetail.wagenbuch.result')).parentElement?.textContent ?? ''

describe('the Wagenbuch on the toolbar line (KAN-1207)', () => {
  it('«Alle» counts the entries; «Filter», «Ansicht» and refresh on the line, no search; every heading filters', async () => {
    const onRefresh = vi.fn()
    await render(undefined, onRefresh)
    expect(all()).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label: t('stockDetail.wagenbuch.views.all'), shown: '3' }))
    expect(document.querySelector('[data-grid-toolbar] input')).toBeNull()
    expect(screen.getByRole('button', { name: t('common.gridToolbar.filter') })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: t('common.gridToolbar.view') })).toBeInTheDocument()
    for (const column of ['occurredAt', 'category', 'amount', 'source']) {
      expect(screen.getByRole('button', { name: t('common.gridFilter.headingOpen', { column: t(`stockDetail.wagenbuch.columns.${column}`) }) })).toBeInTheDocument()
    }
    await userEvent.click(screen.getByRole('button', { name: t('common.refresh') }))
    expect(onRefresh).toHaveBeenCalledTimes(1)
  })

  it('a link\'s «Herkunft ist Manuell» narrows the rows; the result stays the whole Wagenbuch\'s', async () => {
    const before = await (async () => {
      await render()
      const text = result()
      cleanup()
      return text
    })()
    const filters = JSON.stringify([{ id: 'p', fieldId: 'source', type: 'select', condition: 'is', value: 'manual' }])
    await render(`/stock/st-1?tab=wagenbuch&wagenbuchFilters=${encodeURIComponent(filters)}`)
    expect(within(table()).queryByText(t('stockEnums.ledgerCategory.einstandspreis'))).toBeNull()
    expect(within(table()).getByText(t('stockEnums.ledgerCategory.aufbereitung'))).toBeInTheDocument()
    expect(result()).toBe(before)
    expect(all()).toHaveAttribute('aria-pressed', 'false')
  })

  it('«Betrag» filters on the signed effect the cell shows: «mindestens 0» keeps the revenue only', async () => {
    const filters = JSON.stringify([{ id: 'p', fieldId: 'amount', type: 'number', condition: 'atLeast', value: 0 }])
    await render(`/stock/st-1?tab=wagenbuch&wagenbuchFilters=${encodeURIComponent(filters)}`)
    expect(within(table()).getByText(t('stockEnums.ledgerCategory.zusatzerloes'))).toBeInTheDocument()
    expect(within(table()).queryByText(t('stockEnums.ledgerCategory.aufbereitung'))).toBeNull()
  })

  it('«Betrag» is money: its editor takes francs in the kit\'s ChfInput (ui-formats.md)', async () => {
    await render()
    await userEvent.click(screen.getByRole('button', { name: t('common.gridFilter.headingOpen', { column: t('stockDetail.wagenbuch.columns.amount') }) }))
    const editor = await screen.findByRole('dialog')
    const [input] = within(editor).getAllByRole('textbox')
    await userEvent.type(input, '1250')
    // The kit's ChfInput groups and prefixes as you type; a bare NumberInput would read «1'250».
    expect(input).toHaveValue("CHF 1'250")
  })

  it('withheld amounts (KAN-872): no «Betrag» filter, and a link\'s «Betrag» predicate is dropped (ADR-102)', () => {
    const filters = JSON.stringify([{ id: 'p', fieldId: 'amount', type: 'number', condition: 'atLeast', value: 0 }])
    installFakeBackend([])
    renderWithProviders(
      <WagenbuchTab entries={ENTRIES.map((e) => ({ ...e, amount: null }))} locale="de-CH" onRecordCost={async () => {}} canRecordCost={false} />,
      { route: `/stock/st-1?tab=wagenbuch&wagenbuchFilters=${encodeURIComponent(filters)}` },
    )
    expect(screen.queryByRole('button', { name: t('common.gridFilter.headingOpen', { column: t('stockDetail.wagenbuch.columns.amount') }) })).toBeNull()
    expect(screen.getByRole('button', { name: t('common.gridFilter.headingOpen', { column: t('stockDetail.wagenbuch.columns.category') }) })).toBeInTheDocument()
    // The predicate is neither applied nor shown: every entry stays, «Alle» is current.
    expect(within(table()).getAllByRole('row')).toHaveLength(ENTRIES.length + 1)
    expect(all()).toHaveAttribute('aria-pressed', 'true')
  })

  it('a role reading Lager «ohne Preise» is offered no «Betrag» filter, on an empty Wagenbuch either', async () => {
    installFakeBackend([readerSession({ stock: false })])
    renderWithProviders(
      <>
        <SessionProbe />
        <WagenbuchTab entries={[]} locale="de-CH" onRecordCost={async () => {}} canRecordCost={false} />
      </>,
      { route: '/stock/st-1?tab=wagenbuch' },
    )
    await screen.findByTestId('session')
    await userEvent.click(screen.getByRole('button', { name: t('common.gridToolbar.filter') }))
    const panel = await screen.findByRole('dialog')
    expect(within(panel).getByText(t('stockDetail.wagenbuch.columns.category'))).toBeInTheDocument()
    expect(within(panel).queryByText(t('stockDetail.wagenbuch.columns.amount'))).toBeNull()
  })

  it('a filter that leaves no entry says so; «Filter zurücksetzen» clears it', async () => {
    const filters = JSON.stringify([{ id: 'p', fieldId: 'category', type: 'select', condition: 'is', value: 'garantie' }])
    await render(`/stock/st-1?tab=wagenbuch&wagenbuchFilters=${encodeURIComponent(filters)}`)
    await userEvent.click(screen.getByRole('button', { name: t('stockDetail.wagenbuch.emptyFiltered.action') }))
    expect(await within(table()).findByText(t('stockEnums.ledgerCategory.aufbereitung'))).toBeInTheDocument()
    await waitFor(() => expect(screen.getByTestId('location')).not.toHaveTextContent('wagenbuchFilters='))
  })
})

describe('filterWagenbuch: a date is the day it shows in Zurich (ADR-389)', () => {
  it('an entry booked at 23:30 UTC on the 12th is the 13th in Zurich', () => {
    const fields = buildWagenbuchFilterFields((key) => key)
    const late = entry('l-9', 'reparatur', 'cost', '100.00', '2026-03-12T23:30:00Z')
    const from13 = [{ id: 'p', fieldId: 'occurredAt', type: 'date' as const, condition: 'onOrAfter' as const, value: '2026-03-13' }]
    expect(filterWagenbuch([late], from13, fields).map((e) => e.id)).toEqual(['l-9'])
    const to12 = [{ id: 'p', fieldId: 'occurredAt', type: 'date' as const, condition: 'onOrBefore' as const, value: '2026-03-12' }]
    expect(filterWagenbuch([late], to12, fields)).toEqual([])
  })
})
