// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { screen, within } from '@testing-library/react'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend } from '../../../../test/fakeBackend'
import type { LedgerEntryRead } from '../../../../api/types'
import { WagenbuchTab } from './WagenbuchTab'

// KAN-872 PR-3 (ADR-370): a role reading Bestand «ohne Preise» gets the Wagenbuch's entries with
// their amounts null. The rows stay (what was booked, when); the amounts and the result read «—»,
// never CHF 0 — a result of zero would be a figure the reader was never given.

const ENTRY: LedgerEntryRead = {
  id: 'l-1',
  stockItemId: 'st-1',
  category: 'aufbereitung',
  direction: 'cost',
  amount: '480.00',
  occurredAt: '2026-12-01T08:00:00Z',
  sourceRef: 'k-1',
  isAuto: false,
  createdAt: '2026-12-01T08:00:00Z',
}

function renderTab(entries: LedgerEntryRead[]) {
  installFakeBackend([
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'u-1', firstName: 'Mia', lastName: 'Muster', email: 'mia@example.ch', accessRoles: ['sales'], isDealerManager: false },
        activeDealership: { id: 'dealership-1', legalName: 'Test Motors AG' },
        memberships: [{ id: 'dealership-1', legalName: 'Test Motors AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: [],
      }),
    },
  ])
  renderWithProviders(<WagenbuchTab entries={entries} locale="de-CH" onRecordCost={async () => {}} canRecordCost={false} />)
}

describe('WagenbuchTab — the amounts withheld (KAN-872 PR-3)', () => {
  it('shows the amounts and the result when they are given', () => {
    renderTab([ENTRY])
    const table = screen.getByRole('table')
    expect(within(table).getByText(/480\.00/)).toBeInTheDocument()
    expect(screen.getByText(i18n.t('stockDetail.wagenbuch.result')).parentElement?.textContent).toMatch(/480\.00/)
  })

  it('reads «—» for every withheld amount and for the result, never CHF 0', () => {
    renderTab([{ ...ENTRY, amount: null }, { ...ENTRY, id: 'l-2', category: 'reparatur', amount: null }])
    const rows = within(screen.getByRole('table')).getAllByRole('row').slice(1)
    expect(rows).toHaveLength(2)
    for (const row of rows) expect(row.textContent).toContain('—')
    const result = screen.getByText(i18n.t('stockDetail.wagenbuch.result')).parentElement
    expect(result?.textContent).toContain('—')
    expect(result?.textContent).not.toMatch(/CHF/)
    expect(screen.getByRole('table').textContent).not.toMatch(/CHF/)
  })
})
