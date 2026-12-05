// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useLocation, useNavigate } from 'react-router-dom'
import { renderWithProviders } from '../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend } from '../test/fakeBackend'
import type { UserRead } from '../api/types'
import { DmsShell } from './DmsShell'

// KAN-910 PR-1 (D-A-42 … D-A-46): the collapsible groups «Verwaltung» and «Nexotec».
// Who sees which group (criterion 7), the open/close rule (criterion 2) and the
// narrow flyout (criterion 6), on the real shell.

type Who = 'betriebsAdmin' | 'sales' | 'technician' | 'staff'

const SESSIONS: Record<Who, { role: UserRead['role']; accessRoles: string[]; manager: boolean }> = {
  betriebsAdmin: { role: 'gm', accessRoles: ['sales', 'aftersales'], manager: true },
  sales: { role: 'sales', accessRoles: ['sales'], manager: false },
  technician: { role: 'technician', accessRoles: ['aftersales'], manager: false },
  staff: { role: 'admin', accessRoles: ['platform_admin'], manager: false },
}

const JSDOM_WIDTH = window.innerWidth

function renderShell(who: Who, { route = '/', wide = true } = {}) {
  Object.defineProperty(window, 'innerWidth', { configurable: true, writable: true, value: wide ? 1920 : 800 })
  const session = SESSIONS[who]
  installFakeBackend([
    {
      method: 'GET',
      match: /\/me\/preferences\/ui$/,
      handler: () => ({ payload: { schemaVersion: 1, sidebarCollapsed: false, uiLanguage: 'de', density: 'default' } }),
    },
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: {
          id: 'user-1', dealershipId: 'd-1', firstName: 'Test', lastName: 'User', email: 'user@example.ch',
          phone: null, role: session.role, accessRoles: session.accessRoles,
          // The home Betrieb's flag says the opposite on purpose: the shell reads the active one's.
          isDealerManager: !session.manager,
          employmentStatus: 'active', authIdentityId: 'auth-1', status: 'active', version: 1,
          createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
        },
        activeDealership: { id: 'd-1', legalName: 'Garage Nord AG' },
        memberships: [{ id: 'd-1', legalName: 'Garage Nord AG' }],
        entitlements: ALL_ENTITLEMENTS,
        isActiveDealershipManager: session.manager,
      }),
    },
    { method: 'GET', match: /^\/dealerships\/d-1\/status$/, handler: () => ({ dealershipId: 'd-1', state: 'ok', attentionCount: 0, items: [] }) },
  ])
  return renderWithProviders(
    <DmsShell>
      <Navigator />
    </DmsShell>,
    { route },
  )
}

/** Stands in for the page: shows where the router is and goes elsewhere on demand. */
function Navigator() {
  const navigate = useNavigate()
  return (
    <div>
      <div data-testid="location">{useLocation().pathname}</div>
      {['/contacts', '/administration/users', '/administration/locations', '/platform/users'].map((path) => (
        <button key={path} type="button" onClick={() => navigate(path)}>
          {`go ${path}`}
        </button>
      ))}
    </div>
  )
}

async function sidebar() {
  return screen.findByRole('navigation', { name: 'Hauptnavigation' })
}

function heading(nav: HTMLElement, name: 'Verwaltung' | 'Nexotec') {
  return within(nav).getByRole('button', { name })
}

async function go(path: string) {
  await userEvent.click(screen.getByRole('button', { name: `go ${path}` }))
  await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent(path))
}

afterEach(() => {
  Object.defineProperty(window, 'innerWidth', { configurable: true, writable: true, value: JSDOM_WIDTH })
})

describe('who sees which group (KAN-910 criterion 7)', () => {
  it('the Betriebs-Admin of the active Betrieb sees «Verwaltung» with the dealer entries, and no «Nexotec»', async () => {
    renderShell('betriebsAdmin')
    const nav = await sidebar()
    const verwaltung = await within(nav).findByRole('button', { name: 'Verwaltung' })
    expect(within(nav).queryByRole('button', { name: 'Nexotec' })).not.toBeInTheDocument()
    await userEvent.click(verwaltung)
    const entries = document.getElementById(verwaltung.getAttribute('aria-controls')!)!
    const links = within(entries).getAllByRole('link')
    // The twenty dealer entries less Status, which moved to the account menu (criterion 8),
    // and less two: labour rates, service catalogue and planner resources are the one menu
    // «Werkstatt» (KAN-963, ruling 197).
    expect(links).toHaveLength(17)
    expect(links.map((link) => link.getAttribute('href'))).toContain('/administration/workshop')
    expect(links.map((link) => link.getAttribute('href'))).not.toContain('/administration/status')
    expect(links.every((link) => link.getAttribute('href')!.startsWith('/administration/'))).toBe(true)
  })

  it.each(['sales', 'technician'] as const)('a %s user without the flag sees neither group', async (who) => {
    renderShell(who)
    const nav = await sidebar()
    expect(await within(nav).findByText('Kontakte')).toBeInTheDocument()
    expect(within(nav).queryByRole('button', { name: 'Verwaltung' })).not.toBeInTheDocument()
    expect(within(nav).queryByRole('button', { name: 'Nexotec' })).not.toBeInTheDocument()
    expect(nav.querySelector('a[href^="/administration/"], a[href^="/platform/"]')).toBeNull()
  })

  it('platform staff see «Verwaltung» and «Nexotec», the nine Nexotec entries in the second', async () => {
    renderShell('staff')
    const nav = await sidebar()
    expect(await within(nav).findByRole('button', { name: 'Verwaltung' })).toBeInTheDocument()
    const nexotec = heading(nav, 'Nexotec')
    await userEvent.click(nexotec)
    const entries = document.getElementById(nexotec.getAttribute('aria-controls')!)!
    expect(within(entries).getAllByRole('link').map((link) => link.getAttribute('href'))).toEqual([
      '/administration/account-recovery',
      '/settings/reference',
      '/platform/translations',
      '/platform/onboarding',
      '/platform/users',
      '/platform/offboarding',
      '/platform/providers',
      '/platform/legal-documents',
      '/platform/status',
    ])
  })
})

describe('a collapsible group opens and closes with the page (KAN-910 criterion 2)', () => {
  it('is closed when the shell mounts outside it', async () => {
    renderShell('betriebsAdmin')
    const nav = await sidebar()
    expect(await within(nav).findByRole('button', { name: 'Verwaltung' })).toHaveAttribute('aria-expanded', 'false')
    expect(within(nav).queryByRole('link', { name: 'Benutzer' })).not.toBeInTheDocument()
  })

  it('is open when the shell mounts on a page inside it, the entry marked', async () => {
    renderShell('betriebsAdmin', { route: '/administration/users' })
    const nav = await sidebar()
    expect(await within(nav).findByRole('button', { name: 'Verwaltung' })).toHaveAttribute('aria-expanded', 'true')
    expect(within(nav).getByRole('link', { name: 'Benutzer' })).toBeInTheDocument()
  })

  // KAN-963 (ADR-266): a tab of a Verwaltung menu has an address below the menu's — arriving
  // there opens the group and marks the menu's one entry, as for a screen of its own.
  it('opens on arrival at a tab of «Werkstatt» and marks the menu current', async () => {
    renderShell('betriebsAdmin', { route: '/administration/workshop/parts' })
    const nav = await sidebar()
    const verwaltung = await within(nav).findByRole('button', { name: 'Verwaltung' })
    await waitFor(() => expect(verwaltung).toHaveAttribute('aria-expanded', 'true'))
    const entries = document.getElementById(verwaltung.getAttribute('aria-controls')!)!
    const current = within(entries).getAllByRole('link').filter((link) => link.getAttribute('aria-current') === 'page')
    expect(current.map((link) => link.getAttribute('href'))).toEqual(['/administration/workshop'])
  })

  it('opens on arrival inside and closes again on leaving', async () => {
    renderShell('betriebsAdmin', { route: '/contacts' })
    const nav = await sidebar()
    const verwaltung = await within(nav).findByRole('button', { name: 'Verwaltung' })
    await go('/administration/users')
    expect(verwaltung).toHaveAttribute('aria-expanded', 'true')
    await go('/contacts')
    expect(verwaltung).toHaveAttribute('aria-expanded', 'false')
  })

  it('stays closed when the user closes it while inside, also moving to another page inside', async () => {
    renderShell('betriebsAdmin', { route: '/administration/users' })
    const nav = await sidebar()
    const verwaltung = await within(nav).findByRole('button', { name: 'Verwaltung' })
    await userEvent.click(verwaltung)
    expect(verwaltung).toHaveAttribute('aria-expanded', 'false')
    await go('/administration/locations')
    expect(verwaltung).toHaveAttribute('aria-expanded', 'false')
  })

  it('closes a group the user opened by hand when the user goes to another page outside it', async () => {
    renderShell('staff', { route: '/contacts' })
    const nav = await sidebar()
    const nexotec = await within(nav).findByRole('button', { name: 'Nexotec' })
    await userEvent.click(nexotec)
    expect(nexotec).toHaveAttribute('aria-expanded', 'true')
    await go('/administration/users')
    expect(nexotec).toHaveAttribute('aria-expanded', 'false')
    // …while the group the user arrived in opened.
    expect(heading(nav, 'Verwaltung')).toHaveAttribute('aria-expanded', 'true')
  })

  it('stores nothing: a new shell starts from the rule again', async () => {
    const first = renderShell('betriebsAdmin', { route: '/contacts' })
    const nav = await sidebar()
    const verwaltung = await within(nav).findByRole('button', { name: 'Verwaltung' })
    const stored = JSON.stringify({ ...window.localStorage })
    await userEvent.click(verwaltung)
    expect(verwaltung).toHaveAttribute('aria-expanded', 'true')
    // Opening a group writes nothing to the browser's storage; the UI preferences have no
    // field for it either (the spec's `ui.navGroupsCollapsed` is struck).
    expect(JSON.stringify({ ...window.localStorage })).toBe(stored)
    first.unmount()
    renderShell('betriebsAdmin', { route: '/contacts' })
    expect(await within(await sidebar()).findByRole('button', { name: 'Verwaltung' })).toHaveAttribute(
      'aria-expanded',
      'false',
    )
  })
})

describe('the narrow sidebar (KAN-910 criterion 6)', () => {
  it('shows each group as one icon, active inside, opening a flyout of its entries from the keyboard', async () => {
    renderShell('staff', { route: '/administration/users', wide: false })
    const nav = await sidebar()
    const verwaltung = await within(nav).findByRole('button', { name: 'Verwaltung' })
    expect(verwaltung).toHaveAttribute('data-active', 'true')
    expect(within(nav).getByRole('button', { name: 'Nexotec' })).not.toHaveAttribute('data-active')
    expect(within(nav).queryByRole('link', { name: 'Benutzer' })).not.toBeInTheDocument()

    verwaltung.focus()
    await userEvent.keyboard('{Enter}')
    const flyout = await screen.findByRole('menu', { name: 'Verwaltung' })
    expect(within(flyout).getAllByRole('menuitem')).toHaveLength(17)
    expect(within(flyout).getByRole('menuitem', { name: 'Benutzer' })).toHaveAttribute('aria-current', 'page')
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('menu', { name: 'Verwaltung' })).not.toBeInTheDocument())
    await waitFor(() => expect(verwaltung).toHaveFocus())
  })

  it('reaches every entry reachable wide: a flyout entry navigates', async () => {
    renderShell('staff', { route: '/contacts', wide: false })
    const nav = await sidebar()
    await userEvent.click(await within(nav).findByRole('button', { name: 'Nexotec' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Plattform-Benutzer' }))
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/platform/users'))
  })
})
