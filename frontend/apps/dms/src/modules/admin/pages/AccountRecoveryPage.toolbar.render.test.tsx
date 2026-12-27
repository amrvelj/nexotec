// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useLocation } from 'react-router-dom'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, type FakeBackend } from '../../../test/fakeBackend'
import { AccountRecoveryPage } from './AccountRecoveryPage'

// KAN-1207 (UIR-04, ADR-377): Kontowiederherstellung's result on the toolbar line — «Alle» and the user's own views,
// «Filter» on every column, «Ansicht», refresh; no toolbar search (the form above finds an exact address or a
// Betrieb). The result is read whole and sorts and filters in the browser (ADR-158, ADR-338).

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
const USERS = /\/platform\/users$/

const account = (id: string, firstName: string, lastName: string, over: Record<string, unknown> = {}) => ({
  id, dealershipId: 'd-1', dealershipName: 'Garage Nord AG', email: `${firstName.toLowerCase()}@garage-nord.ch`, firstName, lastName,
  status: 'active', isDealerManager: false, isPlatformStaff: false, hasPassword: true, lockedUntil: null, failedLoginAttempts: 0,
  mfaEnrolled: true, openSessions: 1, version: 1, ...over,
})
const ROWS = [
  account('u-1', 'Anna', 'Keller', { isDealerManager: true, lockedUntil: '2026-12-25T09:15:00Z', failedLoginAttempts: 5 }),
  account('u-2', 'Beat', 'Frei', { mfaEnrolled: false, openSessions: 0 }),
  account('u-3', 'Chiara', 'Rossi', { status: 'invited', hasPassword: false, openSessions: 0 }),
]

function LocationProbe() {
  return <span data-testid="location">{useLocation().search}</span>
}

function serve(): FakeBackend {
  return installFakeBackend([
    { method: 'GET', match: /\/dealerships$/, handler: () => ({ items: [{ id: 'd-1', legalName: 'Garage Nord AG', tradeName: null }], nextCursor: null }) },
    { method: 'GET', match: USERS, handler: () => ({ items: ROWS, nextCursor: null }) },
  ])
}

function render(route = '/platform/dealerships/account-recovery?dealershipId=d-1') {
  return renderWithProviders(
    <>
      <AccountRecoveryPage />
      <LocationProbe />
    </>,
    { route },
  )
}
const names = (grid: HTMLElement) => within(grid).getAllByRole('row').slice(1).map((row) => row.textContent ?? '')

afterEach(() => {
  cleanup()
  window.localStorage.clear()
})

describe('Kontowiederherstellung on the toolbar line (KAN-1207)', () => {
  it('«Alle» counts the whole result; «Filter», «Ansicht» and refresh on the line, no toolbar search', async () => {
    serve()
    render()
    await screen.findByText('Anna Keller')
    await waitFor(() => expect(all()).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label: t('recovery.views.all'), shown: '3' })))
    expect(document.querySelector('[data-grid-toolbar] input')).toBeNull()
    expect(screen.getByRole('button', { name: t('common.gridToolbar.filter') })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: t('common.gridToolbar.view') })).toBeInTheDocument()
  })

  it('a link\'s «Zweiter Faktor ist Keiner» narrows in the browser, without reading again', async () => {
    const backend = serve()
    const filters = JSON.stringify([{ id: 'p', fieldId: 'mfa', type: 'select', condition: 'is', value: 'none' }])
    render(`/platform/dealerships/account-recovery?dealershipId=d-1&filters=${encodeURIComponent(filters)}`)
    await screen.findByText('Beat Frei')
    expect(screen.queryByText('Anna Keller')).toBeNull()
    expect(backend.callsTo(USERS, 'GET')).toHaveLength(1)
    expect(all()).toHaveAttribute('aria-label', expect.stringMatching(/3/))
  })

  it('«Offene Sitzungen», which never sorted, sorts now — in the browser, the sort in the URL', async () => {
    const user = userEvent.setup()
    serve()
    render()
    await screen.findByText('Anna Keller')
    const grid = screen.getByRole('table')
    await user.click(within(grid).getByRole('columnheader', { name: t('recovery.columns.sessions') }))
    await waitFor(() => expect(names(grid)[2]).toContain('Anna Keller'))
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('sort=sessions%3Aasc'))
  })

  it('an account with both badges is «Betriebs-Admin und Nexotec-Mitarbeiter», never hidden under one of them', async () => {
    installFakeBackend([
      { method: 'GET', match: /\/dealerships$/, handler: () => ({ items: [], nextCursor: null }) },
      {
        method: 'GET',
        match: USERS,
        handler: () => ({ items: [...ROWS, account('u-9', 'Eva', 'Staff', { isDealerManager: true, isPlatformStaff: true })], nextCursor: null }),
      },
    ])
    const both = JSON.stringify([{ id: 'p', fieldId: 'roles', type: 'select', condition: 'is', value: 'both' }])
    render(`/platform/dealerships/account-recovery?dealershipId=d-1&filters=${encodeURIComponent(both)}`)
    expect(await screen.findByText('Eva Staff')).toBeInTheDocument()
    expect(screen.queryByText('Anna Keller')).toBeNull()
  })

  it('the name filter finds the e-mail address the name cell shows', async () => {
    serve()
    const filters = JSON.stringify([{ id: 'p', fieldId: 'name', type: 'text', condition: 'contains', value: 'chiara@' }])
    render(`/platform/dealerships/account-recovery?dealershipId=d-1&filters=${encodeURIComponent(filters)}`)
    expect(await screen.findByText('Chiara Rossi')).toBeInTheDocument()
    expect(screen.queryByText('Anna Keller')).toBeNull()
  })

  it('a new search starts unfiltered', async () => {
    const user = userEvent.setup()
    serve()
    const filters = JSON.stringify([{ id: 'p', fieldId: 'mfa', type: 'select', condition: 'is', value: 'none' }])
    render(`/platform/dealerships/account-recovery?dealershipId=d-1&filters=${encodeURIComponent(filters)}`)
    await screen.findByText('Beat Frei')
    await user.type(screen.getByLabelText(t('recovery.search.email')), 'anna@garage-nord.ch')
    await user.click(screen.getByRole('button', { name: t('recovery.search.submit') }))
    await waitFor(() => expect(screen.getByTestId('location')).not.toHaveTextContent('filters='))
  })

  it('the filtered-empty state clears the filters, and the search stays', async () => {
    const user = userEvent.setup()
    serve()
    const filters = JSON.stringify([{ id: 'p', fieldId: 'roles', type: 'select', condition: 'is', value: 'staff' }])
    render(`/platform/dealerships/account-recovery?dealershipId=d-1&filters=${encodeURIComponent(filters)}`)
    await user.click(await screen.findByRole('button', { name: t('recovery.emptyFiltered.action') }))
    expect(await screen.findByText('Anna Keller')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByTestId('location')).not.toHaveTextContent('filters='))
    expect(screen.getByTestId('location')).toHaveTextContent('dealershipId=d-1')
  })
})
