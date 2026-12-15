// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend, status, type FakeRoute } from '../../../../test/fakeBackend'
import type { StockItemValuationList, StockItemValuationRead } from '../../../../api/types'
import { EvaluationTab } from './EvaluationTab'

// KAN-927 PR-2 (PRD-Stock FR-I-16) — the stock car's valuations: every one,
// newest first, with date, actor, source and figure; the current one with its
// delta against the previous in CHF and %; «Neue Bewertung» opens the
// valuation module's dialog. Before, the tab showed Stock's one pointer.
// KAN-101 still holds: a manual figure is marked manual, never printed raw.

const CURRENT: StockItemValuationRead = {
  valuationId: 'v-3',
  valuationNumber: 'B-000003',
  createdAt: '2026-12-01T08:00:00Z',
  createdBy: 'u-1',
  createdByLabel: 'Ada Tester',
  source: 'manual',
  finalOffer: '18500.00',
  status: 'valid',
  isCurrent: true,
}
const PREVIOUS: StockItemValuationRead = {
  ...CURRENT,
  valuationId: 'v-2',
  valuationNumber: 'B-000002',
  createdAt: '2026-11-01T08:00:00Z',
  createdByLabel: null,
  source: 'auto_i_dat',
  finalOffer: '20000.00',
  status: 'expired',
  isCurrent: false,
}
const TWO: StockItemValuationList = {
  items: [CURRENT, PREVIOUS],
  currentDelta: { amount: '-1500.00', percent: '-7.5', previousValuationId: 'v-2' },
}

function session(writableCapabilities: string[]): FakeRoute {
  return {
    method: 'GET',
    match: /\/auth\/me$/,
    handler: () => ({
      user: { id: 'u-1', firstName: 'Mia', lastName: 'Muster', email: 'mia@example.ch', accessRoles: ['sales'], isDealerManager: false },
      activeDealership: { id: 'dealership-1', legalName: 'Test Motors AG' },
      memberships: [{ id: 'dealership-1', legalName: 'Test Motors AG' }],
      entitlements: ALL_ENTITLEMENTS,
      writableCapabilities,
    }),
  }
}

function renderTab(list: StockItemValuationList | ReturnType<typeof status>, writable: string[] = ['valuations']) {
  const backend = installFakeBackend([
    session(writable),
    { method: 'GET', match: /^\/inventory\/stock-items\/st-1\/valuations$/, handler: () => list },
    { method: 'GET', match: /^\/valuations\/v-3$/, handler: () => ({ id: 'v-3', valuationNumber: 'B-000003' }) },
  ])
  renderWithProviders(<EvaluationTab stockItemId="st-1" locale="de-CH" vin="WVWZZZ1KZAW927001" firstRegistrationDate={null} />)
  return backend
}

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('EvaluationTab — the car’s valuations (KAN-927 PR-2, FR-I-16)', () => {
  it('lists every valuation newest first with date, actor, source and figure', async () => {
    renderTab(TWO)

    const list = await screen.findByRole('list', { name: i18n.t('stockDetail.evaluation.listLabel') })
    const rows = within(list).getAllByRole('listitem')
    expect(rows.map((row) => within(row).getByRole('link').textContent)).toEqual(['B-000003', 'B-000002'])
    expect(within(rows[0]).getByRole('link')).toHaveAttribute('href', '/valuations/v-3')
    expect(within(rows[0]).getByText(/Ada Tester/)).toBeInTheDocument()
    expect(within(rows[0]).getByText("CHF 18'500.00")).toBeInTheDocument()
    expect(within(rows[0]).getByText(i18n.t('stockDetail.evaluation.current'))).toBeInTheDocument()
    expect(within(rows[0]).getByText(i18n.t('valuationEnums.status.valid'))).toBeInTheDocument()
    // An actor the Betrieb does not name is said, never left blank.
    expect(within(rows[1]).getByText(new RegExp(i18n.t('stockDetail.evaluation.unknownActor')))).toBeInTheDocument()
    expect(within(rows[1]).getByText(i18n.t('valuationEnums.status.expired'))).toBeInTheDocument()
  })

  it('shows the current valuation’s delta against the previous, in CHF and %', async () => {
    renderTab(TWO)

    const rows = within(await screen.findByRole('list')).getAllByRole('listitem')
    const delta = within(rows[0]).getByLabelText(i18n.t('stockDetail.evaluation.deltaLabel'))
    // KAN-949: the delta's sign is spaced as every negative amount is.
    expect(delta).toHaveTextContent("− CHF 1'500.00 (−7.5 %)")
    // Only the current one carries a delta.
    expect(within(rows[1]).queryByLabelText(i18n.t('stockDetail.evaluation.deltaLabel'))).toBeNull()
  })

  it('marks a manual figure with the translated Manual badge and a provider figure as auto-i-dat (KAN-101)', async () => {
    await i18n.changeLanguage('fr')
    renderTab(TWO)

    const rows = within(await screen.findByRole('list')).getAllByRole('listitem')
    expect(within(rows[0]).getByText('Manuel')).toBeInTheDocument()
    expect(screen.queryByText('manual')).not.toBeInTheDocument()
    expect(within(rows[1]).getByText('auto-i-dat')).toBeInTheDocument()
  })

  it('shows the empty state when the car has no valuation', async () => {
    renderTab({ items: [], currentDelta: null })

    expect(await screen.findByText(i18n.t('stockDetail.evaluation.empty'))).toBeInTheDocument()
    expect(screen.queryByRole('list')).toBeNull()
  })

  // KAN-949 (E2E 2026-12-03): the empty tab offered nothing to do.
  it('the empty state names «Neue Bewertung» as the way, and offers it', async () => {
    renderTab({ items: [], currentDelta: null })

    const empty = await screen.findByTestId('stock-evaluation-empty')
    expect(empty).toHaveTextContent(i18n.t('stockDetail.evaluation.emptyCanCreate'))
    expect(empty).toHaveTextContent(i18n.t('stockDetail.evaluation.newValuation'))
    expect(screen.getByRole('button', { name: i18n.t('stockDetail.evaluation.newValuation') })).toBeInTheDocument()
  })

  it('the empty state tells a role that may not write valuations who can (ADR-104)', async () => {
    renderTab({ items: [], currentDelta: null }, [])

    const empty = await screen.findByTestId('stock-evaluation-empty')
    expect(empty).toHaveTextContent(i18n.t('stockDetail.evaluation.emptyCannotCreate'))
    expect(screen.queryByRole('button', { name: i18n.t('stockDetail.evaluation.newValuation') })).toBeNull()
  })

  it('«Neue Bewertung» opens the valuation dialog, prefilled from the current valuation', async () => {
    const backend = renderTab(TWO)
    const user = userEvent.setup()

    await user.click(await screen.findByRole('button', { name: i18n.t('stockDetail.evaluation.newValuation') }))

    expect(await screen.findByRole('dialog')).toBeInTheDocument()
    expect(backend.calls.some((call) => call.method === 'GET' && call.path === '/valuations/v-3')).toBe(true)
  })

  it('«Neue Bewertung» on a car without a valuation opens the dialog with the car’s VIN', async () => {
    renderTab({ items: [], currentDelta: null })
    const user = userEvent.setup()

    await user.click(await screen.findByRole('button', { name: i18n.t('stockDetail.evaluation.newValuation') }))

    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByDisplayValue('WVWZZZ1KZAW927001')).toBeInTheDocument()
  })

  it('hides «Neue Bewertung» from a session that may not write valuations (ADR-104)', async () => {
    renderTab(TWO, [])

    await screen.findByRole('list')
    expect(screen.queryByRole('button', { name: i18n.t('stockDetail.evaluation.newValuation') })).toBeNull()
  })

  it('says a refused read is not visible for the role', async () => {
    renderTab(status(403, { error: { code: 'forbidden', message: 'Forbidden.' } }))

    expect(await screen.findByRole('alert')).toHaveTextContent(i18n.t('stockDetail.evaluation.notPermitted'))
  })
})

describe('EvaluationTab — Bestand or Bewertungen «ohne Preise» (KAN-872 PR-3)', () => {
  it('reads «—» for a withheld figure and shows no delta, never CHF 0', async () => {
    renderTab({
      items: [{ ...CURRENT, finalOffer: null }, { ...PREVIOUS, finalOffer: null }],
      currentDelta: { amount: null, percent: null, previousValuationId: 'v-2' },
    })

    const list = await screen.findByRole('list', { name: i18n.t('stockDetail.evaluation.listLabel') })
    const rows = within(list).getAllByRole('listitem')
    expect(rows).toHaveLength(2)
    for (const row of rows) {
      expect(within(row).getByText('—')).toBeInTheDocument()
      expect(row.textContent).not.toMatch(/CHF/)
    }
    expect(screen.queryByLabelText(i18n.t('stockDetail.evaluation.deltaLabel'))).not.toBeInTheDocument()
  })
})
