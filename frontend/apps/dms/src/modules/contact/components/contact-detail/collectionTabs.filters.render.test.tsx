// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { FilterPredicate } from '@nexotec/ui-kit'
import i18n, { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { formatDateOnly } from '../../../../shared/format'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, readerSession, type FakeRoute } from '../../../../test/fakeBackend'
import { contact } from '../../../../test/fixtures'
import { SavedViewUrlProbe, expectViewInUrl, seedSavedView } from '../../../../test/savedViewUrl'
import { ContactDetailPage } from '../../pages/ContactDetailPage'
import { OffersContractsTab } from './OffersContractsTab'

// KAN-1106 (Anto, 2026-12-15, option A): Contact 360's collection grids — «Fahrzeuge», «Offerten &
// Verträge», «Externe IDs» — read their rows whole, so every column sorts and filters in the
// browser (ADR-338, ADR-158), a date by «ab» / «bis» a day, the filters and sort in the URL under each
// tab's own keys (ADR-056), saved views restoring both. KAN-1207 (UIR-04): each tab is on the toolbar
// line — «Alle» with its count, own views as tabs (ADR-058), «Filter» with its chips, every column's
// heading filtering. Stock's detail renders the deal grid without it (KAN-927). «Verlauf» keeps its
// cards, filtered by kind of change, by who and by day (`historyFilters`).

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

afterEach(async () => {
  cleanup()
  window.localStorage.clear()
  await i18n.changeLanguage('de')
})

const LANGUAGES = ['de', 'fr', 'it', 'en'] as const
const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)

const party = (id: string, role: string, vin: string, make: string, effectiveFrom = '2026-01-01T00:00:00Z') => ({
  id,
  contactId: 'c1',
  vehicleId: `v-${id}`,
  role,
  effectiveFrom,
  effectiveTo: null,
  vehicle: { id: `v-${id}`, vin, vehicleNumber: null, make, model: 'Golf', modelYear: null, trim: null },
  otherParties: [],
  stockItem: null,
  createdAt: '2026-01-01T00:00:00Z',
  updatedAt: '2026-01-01T00:00:00Z',
})

const VEHICLES = [party('p1', 'driver', 'WVWZZZ1JZXW000001', 'Volkswagen'), party('p2', 'owner', 'TMBZZZ1JZXW000002', 'Skoda', '2026-05-01T00:00:00Z')]

const OFFER = {
  id: 'o1', offerNumber: 'O-000001', status: 'open', contactId: 'c1', contactLabel: 'Anna Muster', vehicleLabel: 'VW Golf',
  grossPrice: '32000.00', margin: null, updatedAt: '2026-02-01T10:00:00Z',
}
const CONTRACT = {
  id: 'k1', contractNumber: 'C-000001', offerId: null, status: 'confirmed', contactId: 'c1', contactLabel: 'Anna Muster',
  vehicleLabel: 'Audi A3', grossPrice: '41000.00', margin: null, updatedAt: '2026-03-01T10:00:00Z',
}

const EXTERNAL_IDS = [
  { id: 'x1', contactId: 'c1', systemName: 'Salesforce', externalId: 'SF-0042', createdAt: '2026-01-01T00:00:00Z' },
  { id: 'x2', contactId: 'c1', systemName: 'AMAG Leasing', externalId: 'AL-7781', createdAt: '2026-02-01T00:00:00Z' },
]

const audit = (id: string, action: string, actorId: string | null, createdAt: string) => ({
  id, entityType: 'contact', entityId: 'c1', tenantId: 'group-1', action, actorId, before: null, after: null, reason: null, createdAt,
})
// A creation by the system, a change by Beat Meier, a merge by him later.
const HISTORY = [
  audit('e1', 'create', null, '2026-01-05T09:00:00Z'),
  audit('e2', 'update', 'user-beat', '2026-02-10T09:00:00Z'),
  audit('e3', 'merge', 'user-beat', '2026-04-20T09:00:00Z'),
]
const actionText = (action: string) => t(`contactDetail.history.actions.${action}`)
/** A history card's line ends in its kind of change; a chip names the change too, so a card is found by its end. */
const cardText = (action: string) => new RegExp(`· ${actionText(action)}$`)
const day = (iso: string) => formatDateOnly(iso, toSwissLocale(i18n.language as SupportedLanguage))

function install(extra: FakeRoute[] = []) {
  return installFakeBackend([
    ...extra,
    { match: /^\/contacts\/c1$/, handler: () => contact({ id: 'c1' }) },
    { match: /^\/contacts\/c1\/phones$/, handler: () => ({ items: [] }) },
    { match: /^\/contacts\/c1\/emails$/, handler: () => ({ items: [] }) },
    { match: /^\/contacts\/c1\/vehicles$/, handler: () => ({ items: VEHICLES }) },
    { match: /^\/contacts\/c1\/external-ids$/, handler: () => ({ items: EXTERNAL_IDS }) },
    { match: /^\/contacts\/c1\/audit-log$/, handler: () => ({ items: HISTORY, nextCursor: null, labels: { 'user-beat': 'Beat Meier' } }) },
    { method: 'GET', match: /^\/sales\/offers$/, handler: () => ({ items: [OFFER], nextCursor: null, total: 1, totalIsEstimate: false }) },
    { method: 'GET', match: /^\/sales\/contracts$/, handler: () => ({ items: [CONTRACT], nextCursor: null, total: 1, totalIsEstimate: false }) },
  ])
}

function renderDetail(search: string) {
  renderWithProviders(
    <>
      <SavedViewUrlProbe />
      <Routes>
        <Route path="/contacts/:id" element={<ContactDetailPage />} />
      </Routes>
    </>,
    { route: `/contacts/c1?${search}` },
  )
}

const inUrl = (predicates: FilterPredicate[]) => encodeURIComponent(JSON.stringify(predicates))
const urlParam = (name: string) => new URLSearchParams(screen.getByTestId('kan1107-search').textContent ?? '').get(name)

/** The chip under the toolbar line naming a filter, in the user's words. */
const findChip = (text: string) => screen.findByText(text)
/** An own view is a tab on the toolbar line: a click applies it. */
async function applyOwnView(name: string) {
  await userEvent.click(await screen.findByRole('button', { name: new RegExp(`^${name}`) }))
}
/** «Alle» is the line's standard tab, counting what the tab read. */
const allTab = () => document.querySelector<HTMLElement>('[data-view-tab="all"]')!

describe('Contact 360 «Fahrzeuge» — views and filters (KAN-1106)', () => {
  const OWNER: FilterPredicate = { id: 'f1', fieldId: 'role', type: 'select', condition: 'is', value: 'owner' }

  it.each(LANGUAGES)('a role filter in the URL narrows the rows and shows as a chip (%s)', async (language) => {
    await i18n.changeLanguage(language)
    install()
    renderDetail(`tab=vehicles&vehiclesFilters=${inUrl([OWNER])}`)

    expect(await screen.findByText('TMBZZZ1JZXW000002')).toBeInTheDocument()
    expect(screen.queryByText('WVWZZZ1JZXW000001')).not.toBeInTheDocument()
    const chip = t('common.filterBuilder.predicateText.is', {
      field: t('contactDetail.vehicles.columns.role'),
      value: t('contactEnums.vehiclePartyRole.owner'),
    })
    expect(await findChip(chip)).toBeInTheDocument()
    expect(screen.queryByText(/MISSING I18N KEY/)).not.toBeInTheDocument()
  })

  it.each(LANGUAGES)('«Seit» ab a day narrows the rows, inclusive, and shows as a chip (%s)', async (language) => {
    await i18n.changeLanguage(language)
    const since: FilterPredicate = { id: 'f2', fieldId: 'effectiveFrom', type: 'date', condition: 'onOrAfter', value: '2026-05-01' }
    install()
    renderDetail(`tab=vehicles&vehiclesFilters=${inUrl([since])}`)

    expect(await screen.findByText('TMBZZZ1JZXW000002')).toBeInTheDocument()
    expect(screen.queryByText('WVWZZZ1JZXW000001')).not.toBeInTheDocument()
    const chip = t('common.filterBuilder.predicateText.onOrAfter', { field: t('contactDetail.vehicles.columns.since'), value: day('2026-05-01') })
    expect(await findChip(chip)).toBeInTheDocument()
  })

  it('«Alle» counts the tab\'s rows; a filter from a heading narrows them and goes into the URL', async () => {
    install()
    renderDetail('tab=vehicles')
    await screen.findByText('WVWZZZ1JZXW000001')
    await waitFor(() => expect(allTab()).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label: t('contactDetail.views.all'), shown: '2' })))
    expect(allTab()).toHaveAttribute('aria-pressed', 'true')

    await userEvent.click(screen.getByRole('button', { name: t('common.gridFilter.headingOpen', { column: t('contactDetail.vehicles.columns.vehicle') }) }))
    const editor = await screen.findByRole('dialog')
    await userEvent.type(within(editor).getByRole('textbox'), 'skoda')

    await waitFor(() => expect(screen.queryByText('WVWZZZ1JZXW000001')).not.toBeInTheDocument())
    expect(screen.getByText('TMBZZZ1JZXW000002')).toBeInTheDocument()
    expect(JSON.parse(urlParam('vehiclesFilters') ?? '[]')).toEqual([
      expect.objectContaining({ fieldId: 'vehicle', condition: 'contains', value: 'skoda' }),
    ])
    expect(screen.getByText(t('common.filterBuilder.predicateText.contains', { field: t('contactDetail.vehicles.columns.vehicle'), value: 'skoda' })))
      .toBeInTheDocument()
  })

  it('a filter that leaves no row says so; «Filter zurücksetzen» clears it, and «Alle» is current again', async () => {
    const none: FilterPredicate = { id: 'f9', fieldId: 'vehicle', type: 'text', condition: 'contains', value: 'tesla' }
    install()
    renderDetail(`tab=vehicles&vehiclesFilters=${inUrl([none])}`)
    expect(await screen.findByText(t('contactDetail.emptyFiltered.title'))).toBeInTheDocument()
    expect(allTab()).toHaveAttribute('aria-pressed', 'false')

    await userEvent.click(screen.getByRole('button', { name: t('contactDetail.emptyFiltered.action') }))
    expect(await screen.findByText('WVWZZZ1JZXW000001')).toBeInTheDocument()
    await waitFor(() => expect(urlParam('vehiclesFilters')).toBeNull())
    expect(allTab()).toHaveAttribute('aria-pressed', 'true')
  })

  it.each([
    ['vehicles', /^\/contacts\/c1\/vehicles$/, 'WVWZZZ1JZXW000001'],
    ['external-ids', /^\/contacts\/c1\/external-ids$/, 'SF-0042'],
    ['offersContracts', /^\/sales\/offers$/, 'O-000001'],
  ] as const)('refresh on the %s tab\'s line reads its rows again', async (tab, read, first) => {
    const backend = install()
    renderDetail(`tab=${tab}`)
    await screen.findByText(first)
    const before = backend.callsTo(read, 'GET').length
    await userEvent.click(screen.getByRole('button', { name: t('common.refresh') }))
    await waitFor(() => expect(backend.callsTo(read, 'GET').length).toBeGreaterThan(before))
  })

  it('a column header sorts the rows in the browser, the sort in the URL as vehiclesSort', async () => {
    install()
    renderDetail('tab=vehicles')
    await screen.findByText('WVWZZZ1JZXW000001')
    const vins = () => screen.getAllByText(/W000\d{3}$/).map((node) => node.textContent)
    expect(vins()).toEqual(['WVWZZZ1JZXW000001', 'TMBZZZ1JZXW000002'])

    await userEvent.click(screen.getByRole('columnheader', { name: t('contactDetail.vehicles.columns.vin') }))
    await waitFor(() => expect(urlParam('vehiclesSort')).toBe('vin:asc'))
    expect(vins()).toEqual(['TMBZZZ1JZXW000002', 'WVWZZZ1JZXW000001'])
  })

  it('a saved view puts its sort and filters into the URL', async () => {
    seedSavedView('contact.vehicles', { id: 'v1', name: 'Meine Halter', snapshot: { sort: [{ field: 'vin', direction: 'desc' }], filters: [OWNER] } })
    install()
    renderDetail('tab=vehicles')
    await screen.findByText('WVWZZZ1JZXW000001')

    await applyOwnView('Meine Halter')
    await expectViewInUrl('vin:desc', [OWNER], { sort: 'vehiclesSort', filters: 'vehiclesFilters' })
    await waitFor(() => expect(screen.queryByText('WVWZZZ1JZXW000001')).not.toBeInTheDocument())
  })
})

describe('Contact 360 «Offerten & Verträge» — views and filters (KAN-1106)', () => {
  const CONTRACTS: FilterPredicate = { id: 'f1', fieldId: 'entityType', type: 'select', condition: 'is', value: 'contract' }

  it.each(LANGUAGES)('a type filter in the URL narrows the rows and shows as a chip (%s)', async (language) => {
    await i18n.changeLanguage(language)
    install()
    renderDetail(`tab=offersContracts&dealsFilters=${inUrl([CONTRACTS])}`)

    expect(await screen.findByText('C-000001')).toBeInTheDocument()
    expect(screen.queryByText('O-000001')).not.toBeInTheDocument()
    const chip = t('common.filterBuilder.predicateText.is', { field: t('salesList.columns.type'), value: t('salesEnums.entityType.contract') })
    expect(await findChip(chip)).toBeInTheDocument()
    expect(screen.queryByText(/MISSING I18N KEY/)).not.toBeInTheDocument()
  })

  it('«Geändert» bis a day narrows the rows, inclusive', async () => {
    const until: FilterPredicate = { id: 'f2', fieldId: 'updatedAt', type: 'date', condition: 'onOrBefore', value: '2026-02-01' }
    install()
    renderDetail(`tab=offersContracts&dealsFilters=${inUrl([until])}`)

    expect(await screen.findByText('O-000001')).toBeInTheDocument()
    expect(screen.queryByText('C-000001')).not.toBeInTheDocument()
  })

  it('a saved view puts its sort and filters into the URL', async () => {
    seedSavedView('contact.deals', { id: 'v1', name: 'Nur Verträge', snapshot: { sort: [{ field: 'number', direction: 'asc' }], filters: [CONTRACTS] } })
    install()
    renderDetail('tab=offersContracts')
    await screen.findByText('O-000001')

    await applyOwnView('Nur Verträge')
    await expectViewInUrl('number:asc', [CONTRACTS], { sort: 'dealsSort', filters: 'dealsFilters' })
    await waitFor(() => expect(screen.queryByText('O-000001')).not.toBeInTheDocument())
  })

  // KAN-872 (MARGIN_FIGURE, the looser setting): the margin is Lager's and Verkauf's.
  it.each([
    ['both read without prices', { stock: false, sales: false } as const, false],
    ['one of them read with prices', { sales: false } as const, true],
  ])('the margin column and its filter field with %s', async (_what, changed, shown) => {
    const margin: FilterPredicate = { id: 'm1', fieldId: 'margin', type: 'number', condition: 'atLeast', value: 999999 }
    install([readerSession(changed)])
    renderDetail(`tab=offersContracts&dealsFilters=${inUrl([margin])}`)
    if (shown) {
      expect(await screen.findByRole('columnheader', { name: t('salesList.columns.margin') })).toBeInTheDocument()
      expect(screen.queryByText('O-000001')).not.toBeInTheDocument()
    } else {
      // A filter on the withheld figure, kept in a link, applies to nothing: the rows stay.
      expect(await screen.findByText('O-000001')).toBeInTheDocument()
      expect(screen.queryByRole('columnheader', { name: t('salesList.columns.margin') })).not.toBeInTheDocument()
      expect(screen.getByRole('columnheader', { name: t('salesList.columns.grossPrice') })).toBeInTheDocument()
    }
  })

  it('without the opt-in (Stock\'s detail, KAN-927) the grid has no control and sorts on no header', async () => {
    install()
    renderWithProviders(
      <OffersContractsTab
        offers={[OFFER] as never}
        contracts={[CONTRACT] as never}
        loading={false}
        error={null}
        locale="de-CH"
      />,
      { route: `/stock/s1?dealsFilters=${inUrl([CONTRACTS])}` },
    )
    expect(await screen.findByText('O-000001')).toBeInTheDocument()
    expect(screen.getByText('C-000001')).toBeInTheDocument()
    expect(document.querySelector('[data-grid-toolbar]')).toBeNull()
    expect(screen.getByRole('columnheader', { name: t('salesList.columns.number') })).not.toHaveAttribute('aria-sort')
  })
})

describe('Contact 360 «Externe IDs» — views and filters (KAN-1106)', () => {
  const SALESFORCE: FilterPredicate = { id: 'f1', fieldId: 'systemName', type: 'text', condition: 'equals', value: 'salesforce' }

  it.each(LANGUAGES)('a system filter in the URL narrows the rows and shows as a chip (%s)', async (language) => {
    await i18n.changeLanguage(language)
    install()
    renderDetail(`tab=external-ids&externalIdsFilters=${inUrl([SALESFORCE])}`)

    expect(await screen.findByText('SF-0042')).toBeInTheDocument()
    expect(screen.queryByText('AL-7781')).not.toBeInTheDocument()
    const chip = t('common.filterBuilder.predicateText.equals', { field: t('contactDetail.externalIds.columns.system'), value: 'salesforce' })
    expect(await findChip(chip)).toBeInTheDocument()
    expect(screen.queryByText(/MISSING I18N KEY/)).not.toBeInTheDocument()
  })

  it('«Verknüpft» ab a day narrows the rows', async () => {
    const linked: FilterPredicate = { id: 'f2', fieldId: 'createdAt', type: 'date', condition: 'onOrAfter', value: '2026-01-15' }
    install()
    renderDetail(`tab=external-ids&externalIdsFilters=${inUrl([linked])}`)

    expect(await screen.findByText('AL-7781')).toBeInTheDocument()
    expect(screen.queryByText('SF-0042')).not.toBeInTheDocument()
  })

  it('a saved view puts its sort and filters into the URL, and the header sorts', async () => {
    seedSavedView('contact.externalIds', { id: 'v1', name: 'Nur Salesforce', snapshot: { sort: [{ field: 'systemName', direction: 'asc' }], filters: [SALESFORCE] } })
    install()
    renderDetail('tab=external-ids')
    const ids = async () => within(await screen.findByRole('table')).getAllByText(/^(SF|AL)-\d+$/).map((node) => node.textContent)
    await screen.findByText('SF-0042')
    expect(await ids()).toEqual(['SF-0042', 'AL-7781'])

    await userEvent.click(screen.getByRole('columnheader', { name: t('contactDetail.externalIds.columns.system') }))
    await waitFor(() => expect(urlParam('externalIdsSort')).toBe('systemName:asc'))
    expect(await ids()).toEqual(['AL-7781', 'SF-0042'])

    await applyOwnView('Nur Salesforce')
    await expectViewInUrl('systemName:asc', [SALESFORCE], { sort: 'externalIdsSort', filters: 'externalIdsFilters' })
    await waitFor(() => expect(screen.queryByText('AL-7781')).not.toBeInTheDocument())
  })
})

describe('Contact 360 «Verlauf» — views and filters over the cards (KAN-1106)', () => {
  const MERGES: FilterPredicate = { id: 'h1', fieldId: 'action', type: 'select', condition: 'is', value: 'merge' }
  const BY_BEAT: FilterPredicate = { id: 'h2', fieldId: 'actor', type: 'select', condition: 'is', value: 'user-beat' }
  const FROM_FEB: FilterPredicate = { id: 'h3', fieldId: 'createdAt', type: 'date', condition: 'onOrAfter', value: '2026-02-10' }
  const TO_FEB: FilterPredicate = { id: 'h4', fieldId: 'createdAt', type: 'date', condition: 'onOrBefore', value: '2026-02-10' }

  it.each(LANGUAGES)('a kind-of-change filter in the URL narrows the cards and shows as a chip (%s)', async (language) => {
    await i18n.changeLanguage(language)
    install()
    renderDetail(`tab=history&historyFilters=${inUrl([MERGES])}`)

    expect(await screen.findByText(cardText('merge'))).toBeInTheDocument()
    expect(screen.queryByText(cardText('create'))).not.toBeInTheDocument()
    expect(screen.queryByText(cardText('update'))).not.toBeInTheDocument()
    const chip = t('common.filterBuilder.predicateText.is', { field: t('contactDetail.history.filterFields.action'), value: actionText('merge') })
    expect(await findChip(chip)).toBeInTheDocument()
    expect(screen.queryByText(/MISSING I18N KEY/)).not.toBeInTheDocument()
  })

  it('who and a day: «Beat Meier» ab the 10th keeps his two cards; bis the 10th, one', async () => {
    install()
    renderDetail(`tab=history&historyFilters=${inUrl([BY_BEAT, FROM_FEB])}`)
    expect(await screen.findByText(cardText('merge'))).toBeInTheDocument()
    expect(screen.getByText(cardText('update'))).toBeInTheDocument()
    expect(screen.queryByText(cardText('create'))).not.toBeInTheDocument()
    expect(await screen.findByText(t('common.filterBuilder.predicateText.is', { field: t('contactDetail.history.filterFields.actor'), value: 'Beat Meier' })))
      .toBeInTheDocument()
    expect(screen.getByText(t('common.filterBuilder.predicateText.onOrAfter', { field: t('contactDetail.history.filterFields.createdAt'), value: day('2026-02-10') })))
      .toBeInTheDocument()
    cleanup()

    install()
    renderDetail(`tab=history&historyFilters=${inUrl([BY_BEAT, TO_FEB])}`)
    expect(await screen.findByText(cardText('update'))).toBeInTheDocument()
    expect(screen.queryByText(cardText('merge'))).not.toBeInTheDocument()
  })

  it('a filter built in the control narrows the cards and goes into the URL as historyFilters', async () => {
    install()
    renderDetail('tab=history')
    await screen.findByText(cardText('create'))

    await userEvent.click(screen.getByRole('button', { name: t('common.gridToolbar.filter') }))
    const fields = await screen.findByRole('group', { name: t('common.gridFilter.filterBy') })
    await userEvent.click(within(fields).getByRole('button', { name: t('contactDetail.history.filterFields.actor') }))
    const editor = await screen.findByRole('dialog')
    await userEvent.click(within(editor).getByLabelText(t('contactDetail.history.system')))

    await waitFor(() => expect(screen.queryByText(cardText('update'))).not.toBeInTheDocument())
    expect(screen.getByText(cardText('create'))).toBeInTheDocument()
    expect(JSON.parse(urlParam('historyFilters') ?? '[]')).toEqual([
      expect.objectContaining({ fieldId: 'actor', condition: 'is', value: '__system__' }),
    ])
  })

  it('a filter that leaves no card says so; «Filter zurücksetzen» clears it; refresh reads the log again', async () => {
    const none: FilterPredicate = { id: 'h9', fieldId: 'action', type: 'select', condition: 'is', value: 'delete' }
    const backend = install()
    renderDetail(`tab=history&historyFilters=${inUrl([none])}`)
    expect(await screen.findByText(t('contactDetail.emptyFiltered.title'))).toBeInTheDocument()
    const before = backend.callsTo(/^\/contacts\/c1\/audit-log$/, 'GET').length
    await userEvent.click(screen.getByRole('button', { name: t('common.refresh') }))
    await waitFor(() => expect(backend.callsTo(/^\/contacts\/c1\/audit-log$/, 'GET').length).toBeGreaterThan(before))

    await userEvent.click(screen.getByRole('button', { name: t('contactDetail.emptyFiltered.action') }))
    expect(await screen.findByText(cardText('create'))).toBeInTheDocument()
    await waitFor(() => expect(urlParam('historyFilters')).toBeNull())
  })

  it('a saved view restores its filters, and a predicate the tab does not offer is dropped (ADR-102)', async () => {
    const unoffered: FilterPredicate = { id: 'hx', fieldId: 'reason', type: 'text', condition: 'contains', value: 'x' }
    seedSavedView('contact.history', { id: 'v1', name: 'Nur Fusionen', snapshot: { sort: [], filters: [MERGES] } })
    install()
    renderDetail(`tab=history&historyFilters=${inUrl([unoffered])}`)
    // The unoffered predicate filters nothing: every card shows.
    expect(await screen.findByText(cardText('create'))).toBeInTheDocument()
    expect(screen.getByText(cardText('merge'))).toBeInTheDocument()

    await applyOwnView('Nur Fusionen')
    await waitFor(() => expect(JSON.parse(urlParam('historyFilters') ?? '[]')).toEqual([MERGES]))
    await waitFor(() => expect(screen.queryByText(cardText('create'))).not.toBeInTheDocument())
    // The card, not the chip in the still open panel.
    expect(screen.getByText(new RegExp(`· ${actionText('merge')}$`))).toBeInTheDocument()
  })
})
