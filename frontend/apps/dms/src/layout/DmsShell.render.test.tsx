// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useLocation } from 'react-router-dom'
import i18n from '../i18n'
import { renderWithProviders } from '../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend } from '../test/fakeBackend'
import type { UserRead } from '../api/types'
import { DmsShell } from './DmsShell'

// KAN-152 item 4 — CLAUDE.md i18n: no user-visible string is hardcoded.
// The sidebar's chrome (nav landmark, collapse toggle, notifications row,
// SOON badges, account menu, language and dealership-switch labels) was
// English in every UI language.

const LANGUAGES = ['de', 'fr', 'it', 'en'] as const

type UserRole = UserRead['role']

// KAN-163 — a Record keyed by the generated union: a UserRole value added
// to the backend fails the typecheck here until it gets a label.
const ALL_USER_ROLES: Record<UserRole, true> = {
  sales: true,
  service_advisor: true,
  finance_manager: true,
  gm: true,
  admin: true,
  technician: true,
  parts: true,
  other: true,
}

const JSDOM_WIDTH = window.innerWidth

function setViewportWidth(width: number) {
  Object.defineProperty(window, 'innerWidth', { configurable: true, writable: true, value: width })
}

function renderShell(
  uiLanguage: (typeof LANGUAGES)[number],
  { wide = true, role = 'service_advisor' as UserRole } = {},
) {
  // AppShell auto-collapses the sidebar below its breakpoint; jsdom's
  // default 1024px is below it.
  setViewportWidth(wide ? 1920 : 800)
  installFakeBackend([
    {
      method: 'GET',
      match: /\/me\/preferences\/ui$/,
      handler: () => ({ payload: { schemaVersion: 1, sidebarCollapsed: false, uiLanguage, density: 'default' } }),
    },
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: {
          id: 'user-1', dealershipId: 'd-1', firstName: 'Test', lastName: 'Advisor', email: 'advisor@example.ch',
          phone: null, role, accessRoles: ['sales'], isDealerManager: false, employmentStatus: 'active',
          authIdentityId: 'auth-1', status: 'active', version: 1,
          createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
        },
        activeDealership: { id: 'd-1', legalName: 'Garage Nord AG' },
        memberships: [
          { id: 'd-1', legalName: 'Garage Nord AG' },
          { id: 'd-2', legalName: 'Garage Süd AG' },
        ], entitlements: ALL_ENTITLEMENTS
      }),
    },
  ])
  return renderWithProviders(
    <DmsShell>
      <Location />
    </DmsShell>,
  )
}

function Location() {
  return <div data-testid="location">{useLocation().pathname}</div>
}

afterEach(async () => {
  setViewportWidth(JSDOM_WIDTH)
  window.localStorage.clear()
  await i18n.changeLanguage('de')
})

describe('DmsShell sidebar — every chrome string is translated (KAN-152)', () => {
  it.each(LANGUAGES)('renders the sidebar chrome in %s', async (lng) => {
    // KAN-438: fr/it load on demand; load the bundle the expected text is read from.
    await i18n.loadLanguages(lng)
    renderShell(lng)
    const tr = (key: string) => i18n.getFixedT(lng)(key)

    const nav = await screen.findByRole('navigation', { name: tr('shell.sidebar.mainNavigation') })
    expect(await within(nav).findByText(tr('shell.sidebar.notifications'))).toBeInTheDocument()
    expect(within(nav).getAllByText(tr('shell.sidebar.soon')).length).toBeGreaterThan(0)
    expect(within(nav).getByRole('button', { name: tr('shell.sidebar.collapseSidebar') })).toBeInTheDocument()

    await userEvent.click(within(nav).getByRole('button', { name: tr('shell.sidebar.accountMenu') }))
    expect(await screen.findByText(tr('shell.sidebar.switchDealership'))).toBeInTheDocument()
    expect(screen.getByText(tr('shell.signOut'))).toBeInTheDocument()
  })

  // KAN-464 PR-4 (Anto, 2026-11-14, Q4 A): suppliers and dealers are Kontakte filtered by
  // role, so the greyed «Partner — bald» entry is gone rather than promising a second register.
  it('master data has no «Partner» entry: suppliers are contacts (KAN-464)', async () => {
    renderShell('de')
    const nav = await screen.findByRole('navigation', { name: i18n.getFixedT('de')('shell.sidebar.mainNavigation') })
    expect(await within(nav).findByRole('link', { name: /^Kontakte/ })).toHaveAttribute('href', '/contacts')
    expect(within(nav).queryByText('Partner')).not.toBeInTheDocument()
    expect(nav.querySelector('a[href="/partners"]')).toBeNull()
  })

  it.each(LANGUAGES)('collapsed: the account menu carries language and notifications in %s', async (lng) => {
    // KAN-438: fr/it load on demand; load the bundle the expected text is read from.
    await i18n.loadLanguages(lng)
    renderShell(lng, { wide: false })
    const tr = (key: string) => i18n.getFixedT(lng)(key)

    const nav = await screen.findByRole('navigation', { name: tr('shell.sidebar.mainNavigation') })
    expect(await within(nav).findByRole('button', { name: tr('shell.sidebar.expandSidebar') })).toBeInTheDocument()

    await userEvent.click(within(nav).getByRole('button', { name: tr('shell.sidebar.accountMenu') }))
    expect(await screen.findByText(tr('shell.sidebar.language'))).toBeInTheDocument()
    // KAN-216: the notifications entry is live — it opens the inbox.
    expect(screen.getByRole('menuitem', { name: i18n.getFixedT(lng)('notifications.bellLabel', { count: 0 }) })).toBeInTheDocument()
  })

  it('the bell shows the unread count and opens the inbox (KAN-216)', async () => {
    renderShell('de')
    const nav = await screen.findByRole('navigation', { name: 'Hauptnavigation' })
    const bell = await within(nav).findByRole('button', { name: 'Benachrichtigungen, 0 ungelesen' })
    await userEvent.click(bell)
    expect(await screen.findByTestId('location')).toHaveTextContent('/notifications')
  })

  it("the account menu's My account entry opens the profile tab (KAN-201)", async () => {
    renderShell('de')
    const nav = await screen.findByRole('navigation', { name: 'Hauptnavigation' })
    await userEvent.click(within(nav).getByRole('button', { name: 'Kontomenü' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Mein Konto' }))

    expect(await screen.findByTestId('location')).toHaveTextContent('/account/profile')
  })

  // Rewritten by KAN-910 PR-1 (D-A-45): «Verwaltung» is shown only to the active Betrieb's
  // Betriebs-Admin and to platform staff — it used to be every user's («never role-hidden»,
  // A-RULE-7 / KAN-200), a ruling D-A-45 retires for the navigation. The endpoint stays the
  // boundary (FR-A-59).
  it('shows a user without the Betriebs-Admin flag no «Verwaltung» group and no Users entry (D-A-45)', async () => {
    renderShell('de')
    const nav = await screen.findByRole('navigation', { name: i18n.getFixedT('de')('shell.sidebar.mainNavigation') })
    expect(await within(nav).findByText('Kontakte')).toBeInTheDocument()
    expect(within(nav).queryByRole('button', { name: 'Verwaltung' })).not.toBeInTheDocument()
    expect(within(nav).queryByText('Benutzer')).not.toBeInTheDocument()
  })

  // Rewritten by KAN-910 PR-1 (D-A-45): account recovery is one of Nexotec's own screens, in
  // the «Nexotec» group platform staff alone see — it used to be listed under Administration
  // for everyone (Anto, 2026-10-22, retired by D-A-45 for the navigation). Since PR-4 it is a tab
  // of the group's menu «Betriebe» (criterion 31).
  it('shows no «Nexotec» group and none of its menus to anyone but platform staff (D-A-45)', async () => {
    renderShell('de')
    const nav = await screen.findByRole('navigation', { name: i18n.getFixedT('de')('shell.sidebar.mainNavigation') })
    expect(await within(nav).findByText('Kontakte')).toBeInTheDocument()
    expect(within(nav).queryByText('Betriebe')).not.toBeInTheDocument()
    expect(within(nav).queryByRole('button', { name: 'Nexotec' })).not.toBeInTheDocument()
    expect(nav.querySelector('a[href^="/platform/"]')).toBeNull()
  })

  it('shows no English chrome to a French user', async () => {
    renderShell('fr')

    const nav = await screen.findByRole('navigation', { name: 'Navigation principale' })
    expect(await within(nav).findByRole('button', { name: 'Replier la barre latérale' })).toBeInTheDocument()
    for (const english of ['SOON', 'Collapse sidebar', 'Account menu']) {
      expect(within(nav).queryByText(english)).not.toBeInTheDocument()
      expect(within(nav).queryByRole('button', { name: english })).not.toBeInTheDocument()
    }
    expect(screen.queryByRole('navigation', { name: 'Main' })).not.toBeInTheDocument()
  })
})

// KAN-163 — the account card used to show `user.role` as-is, so every user
// read the UserRole enum code (`gm`, `service_advisor`) under their name.
describe('DmsShell sidebar — the account card shows a translated job title (KAN-163)', () => {
  it('shows the German job title, not the enum code', async () => {
    renderShell('de', { role: 'gm' })
    const nav = await screen.findByRole('navigation', { name: i18n.getFixedT('de')('shell.sidebar.mainNavigation') })
    expect(await within(nav).findByText('Geschäftsführer')).toBeInTheDocument()
    expect(within(nav).queryByText('gm')).not.toBeInTheDocument()
  })

  it('shows the French job title, not the enum code', async () => {
    renderShell('fr', { role: 'service_advisor' })
    const nav = await screen.findByRole('navigation', { name: 'Navigation principale' })
    expect(await within(nav).findByText('Conseiller de service')).toBeInTheDocument()
    expect(within(nav).queryByText('service_advisor')).not.toBeInTheDocument()
  })

  it('has a label for every UserRole value in every UI language', () => {
    for (const lng of LANGUAGES) {
      for (const role of Object.keys(ALL_USER_ROLES)) {
        expect(i18n.exists(`userRole.${role}`, { lng, fallbackLng: [] }), `${lng}: userRole.${role}`).toBe(true)
      }
    }
  })
})
