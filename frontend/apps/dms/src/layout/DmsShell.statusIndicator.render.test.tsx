// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../i18n'
import { renderWithProviders } from '../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend } from '../test/fakeBackend'
import { DmsShell } from './DmsShell'

// KAN-223 (D-A-38; Anto, 2026-11-14, Q2 A): the status page's compact
// indicator is the Betriebs-Admin's only, and the shell never even asks for
// the page on anyone else's behalf.
// Rewritten by KAN-910 PR-1 (D-A-46): the status page left Verwaltung for the
// account menu, at /status, for every user; the indicator moved from the
// «Status» nav entry to the account card — dot and count wide, a dot on the
// avatar narrow — and is the account button's description.

const USER = {
  id: 'user-1', dealershipId: 'd-1', firstName: 'Test', lastName: 'Advisor', email: 'advisor@example.ch',
  phone: null, role: 'sales', accessRoles: ['sales'], isDealerManager: false,
  employmentStatus: 'active', authIdentityId: 'auth-1', status: 'active', version: 1,
  createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
}

const page = (state: 'ok' | 'warning' | 'blocked', attentionCount: number) => ({
  dealershipId: 'd-1',
  state,
  attentionCount,
  items: [],
})

function renderShell({
  manager,
  status,
  collapsed = false,
}: {
  manager: boolean
  status: ReturnType<typeof page>
  collapsed?: boolean
}) {
  Object.defineProperty(window, 'innerWidth', { configurable: true, writable: true, value: 1920 })
  const backend = installFakeBackend([
    {
      method: 'GET',
      match: /\/me\/preferences\/ui$/,
      handler: () => ({ payload: { schemaVersion: 1, sidebarCollapsed: collapsed, uiLanguage: 'de', density: 'default' } }),
    },
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: USER,
        activeDealership: { id: 'd-1', legalName: 'Garage Nord AG' },
        memberships: [{ id: 'd-1', legalName: 'Garage Nord AG' }],
        entitlements: ALL_ENTITLEMENTS,
        isActiveDealershipManager: manager,
      }),
    },
    { method: 'GET', match: /^\/dealerships\/d-1\/status$/, handler: () => status },
  ])
  renderWithProviders(
    <DmsShell>
      <div />
    </DmsShell>,
  )
  return backend
}

afterEach(async () => {
  window.localStorage.clear()
  await i18n.changeLanguage('de')
})

describe('DmsShell status indicator (KAN-223, KAN-910)', () => {
  const t = (key: string, options?: Record<string, unknown>) => i18n.getFixedT('de')(key, options)

  it('shows the Betriebs-Admin the worst state with the count, at the right of the user card', async () => {
    renderShell({ manager: true, status: page('blocked', 2) })
    const nav = await screen.findByRole('navigation', { name: t('shell.sidebar.mainNavigation') })
    const account = within(nav).getByRole('button', { name: t('shell.sidebar.accountMenu') })
    await waitFor(() =>
      expect(account).toHaveAccessibleDescription(t('statusPage.indicator.attention', { count: 2 })),
    )
    const marker = account.querySelector<HTMLElement>('[data-account-indicator]')!
    expect(marker).toHaveAttribute('data-account-indicator', 'destructive')
    expect(marker).toHaveTextContent('2')
    // No nav entry carries it any more: «Status» is not in the navigation.
    expect(within(nav).queryByRole('link', { name: new RegExp(`^${t('shell.nav.status')}`) })).not.toBeInTheDocument()
  })

  it('shows the Betriebs-Admin a green dot when every item is fine', async () => {
    renderShell({ manager: true, status: page('ok', 0) })
    const nav = await screen.findByRole('navigation', { name: t('shell.sidebar.mainNavigation') })
    const account = within(nav).getByRole('button', { name: t('shell.sidebar.accountMenu') })
    await waitFor(() => expect(account).toHaveAccessibleDescription(t('statusPage.indicator.ok')))
    expect(account.querySelector('[data-account-indicator]')).toHaveAttribute('data-account-indicator', 'success')
  })

  it('puts a dot on the avatar when the sidebar is collapsed', async () => {
    renderShell({ manager: true, status: page('warning', 1), collapsed: true })
    const nav = await screen.findByRole('navigation', { name: t('shell.sidebar.mainNavigation') })
    const account = within(nav).getByRole('button', { name: t('shell.sidebar.accountMenu') })
    await waitFor(() =>
      expect(account).toHaveAccessibleDescription(t('statusPage.indicator.attention', { count: 1 })),
    )
    const dot = account.querySelector<HTMLElement>('[data-account-indicator]')!
    expect(dot).toHaveAttribute('data-account-indicator', 'warning')
    expect(dot.style.position).toBe('absolute')
  })

  it('lists «Status» as the second entry of the account menu for every user, linking /status', async () => {
    renderShell({ manager: false, status: page('blocked', 2) })
    const nav = await screen.findByRole('navigation', { name: t('shell.sidebar.mainNavigation') })
    await userEvent.click(within(nav).getByRole('button', { name: t('shell.sidebar.accountMenu') }))
    const entries = await screen.findAllByRole('menuitem')
    const names = entries.map((entry) => entry.textContent)
    const status = names.indexOf(t('shell.nav.status'))
    expect(names[status - 1]).toBe(t('shell.sidebar.accountSecurity'))
    expect(entries[status]).toHaveAttribute('href', '/status')
  })

  it('shows anyone else no indicator, and never asks for the page', async () => {
    const backend = renderShell({ manager: false, status: page('blocked', 2) })
    const nav = await screen.findByRole('navigation', { name: t('shell.sidebar.mainNavigation') })
    // The shell is signed in (the user card) and has started its own queries —
    // the bell's count is asked in the same render as the status page would be.
    expect(await screen.findByText('Test Advisor')).toBeInTheDocument()
    await waitFor(() => expect(backend.callsTo(/\/me\/notifications\/unread-count$/)).not.toHaveLength(0))
    await new Promise((resolve) => setTimeout(resolve, 50))
    expect(backend.callsTo(/\/dealerships\/d-1\/status$/)).toHaveLength(0)
    expect(within(nav).getByRole('button', { name: t('shell.sidebar.accountMenu') })).not.toHaveAttribute('aria-describedby')
    expect(nav.querySelector('[data-account-indicator]')).toBeNull()
  })
})
