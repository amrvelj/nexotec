// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../i18n'
import { renderWithProviders } from '../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend, readableModulesOf } from '../test/fakeBackend'
import type { ReadableModule } from '../api/types'
import { DmsShell } from './DmsShell'

// KAN-198 (D-A-04, D-A-10): a Betrieb without the `sales` entitlement — a
// service-only garage — never sees a stock, sales or valuations entry. The
// API's 404 is the boundary; the nav merely stops offering what it cannot
// use. Master data is never hidden.
// Rewritten by KAN-910 PR-1 (D-A-45): «Verwaltung» is the Betriebs-Admin's, so
// the session here holds the active Betrieb's flag and opens the group to read
// its entries; reference data moved to the «Nexotec» group, staff's only, and
// is no longer asserted here.

const USER = {
  id: 'user-1', dealershipId: 'd-1', firstName: 'Test', lastName: 'Advisor', email: 'advisor@example.ch',
  phone: null, role: 'service_advisor', accessRoles: ['aftersales'], isDealerManager: false,
  employmentStatus: 'active', authIdentityId: 'auth-1', status: 'active', version: 1,
  createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
}

function renderShell(entitlements: string[], readableModules: ReadableModule[] = readableModulesOf(entitlements), accessRoles = USER.accessRoles) {
  Object.defineProperty(window, 'innerWidth', { configurable: true, writable: true, value: 1920 })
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
        user: { ...USER, accessRoles },
        activeDealership: { id: 'd-1', legalName: 'Garage Nord AG' },
        memberships: [{ id: 'd-1', legalName: 'Garage Nord AG' }],
        entitlements,
        readableModules,
        isActiveDealershipManager: true,
      }),
    },
  ])
  return renderWithProviders(
    <DmsShell>
      <div />
    </DmsShell>,
  )
}

afterEach(async () => {
  window.localStorage.clear()
  await i18n.changeLanguage('de')
})

const t = (key: string) => i18n.getFixedT('de')(key)

/** Opens «Verwaltung» and returns the addresses of the menus it offers. */
async function administrationMenus(nav: HTMLElement) {
  await userEvent.click(await within(nav).findByRole('button', { name: t('shell.nav.administration') }))
  return within(nav)
    .getAllByRole('link', { name: /^Verwaltung: / })
    .map((link) => link.getAttribute('href'))
}

describe('DmsShell navigation follows the module entitlements (KAN-198)', () => {
  // KAN-1873: working time is part of every Betrieb, behind no module; a Nexotec account has none.
  it('everybody of a Betrieb has «Zeit», a Nexotec account has not', async () => {
    const { unmount } = renderShell([])
    const link = await screen.findByRole('link', { name: t('shell.nav.time') })
    expect(link).toHaveAttribute('href', '/time')
    unmount()
    renderShell(ALL_ENTITLEMENTS, undefined, ['platform_admin'])
    const nav = await screen.findByRole('navigation', { name: t('shell.sidebar.mainNavigation') })
    expect(await within(nav).findByText(t('shell.nav.contacts'))).toBeInTheDocument()
    expect(within(nav).queryByRole('link', { name: t('shell.nav.time') })).not.toBeInTheDocument()
  })

  it('a workshop without the sales entitlement sees no sales, stock or valuations entry', async () => {
    renderShell(['aftersales'])
    const nav = await screen.findByRole('navigation', { name: t('shell.sidebar.mainNavigation') })
    expect(await within(nav).findByText(t('shell.nav.contacts'))).toBeInTheDocument()
    // KAN-810: the workshop orders, «Aufträge».
    expect(within(nav).getByText(t('shell.nav.orders'))).toBeInTheDocument()
    // KAN-963 (ADR-258): «Teile» is Aftersales' area — the switch «Parts» is not needed to see it.
    expect(within(nav).getByRole('link', { name: t('shell.nav.parts') })).toHaveAttribute('href', '/parts')
    for (const hidden of ['shell.nav.sales', 'shell.nav.inventory', 'shell.nav.valuations']) {
      expect(within(nav).queryByText(t(hidden))).not.toBeInTheDocument()
    }
    // KAN-910 criterion 16 (FR-A-58): a menu of Verwaltung shows while the Betrieb is entitled
    // to one of its tabs — «Werkstatt» with aftersales, «Verkauf» not without sales, «Betrieb»
    // and «Erweitert» always (some of what they hold belongs to no module).
    expect(await administrationMenus(nav)).toEqual(['/administration/business', '/administration/workshop', '/administration/advanced'])
    // never entitlement-hidden: master data
    expect(within(nav).getByText(t('shell.nav.vehicles'))).toBeInTheDocument()
  })

  it('a Betrieb without aftersales sees no menu «Werkstatt» in administration (KAN-806, KAN-808, KAN-963)', async () => {
    renderShell(['sales'])
    const nav = await screen.findByRole('navigation', { name: t('shell.sidebar.mainNavigation') })
    // By its link: the menu «Verkauf» of the closed group «Verwaltung» holds the same word.
    expect(await within(nav).findByRole('link', { name: t('shell.nav.sales') })).toHaveAttribute('href', '/sales')
    expect(await administrationMenus(nav)).toEqual(['/administration/business', '/administration/sales', '/administration/advanced'])
    for (const hidden of ['shell.nav.orders', 'shell.nav.workshop', 'shell.nav.parts']) {
      expect(within(nav).queryByText(t(hidden))).not.toBeInTheDocument()
    }
  })

  it('a Betrieb without any module keeps the menus «Betrieb» and «Erweitert» (KAN-910 criterion 16)', async () => {
    renderShell([])
    const nav = await screen.findByRole('navigation', { name: t('shell.sidebar.mainNavigation') })
    expect(await administrationMenus(nav)).toEqual(['/administration/business', '/administration/advanced'])
  })

  it('a fully entitled Betrieb sees every module entry', async () => {
    renderShell(ALL_ENTITLEMENTS)
    const nav = await screen.findByRole('navigation', { name: t('shell.sidebar.mainNavigation') })
    for (const shown of ['shell.nav.sales', 'shell.nav.inventory', 'shell.nav.valuations', 'shell.nav.orders']) {
      expect(await within(nav).findByRole('link', { name: t(shown) })).toBeInTheDocument()
    }
    expect(await administrationMenus(nav)).toEqual(['/administration/business', '/administration/sales', '/administration/workshop', '/administration/advanced'])
  })
})

// KAN-872 (ADR-348, ADR-320 amended): within the licence, an entry follows what the Betrieb lets
// the user's roles read — the session's `readableModules`.
describe('DmsShell navigation follows the reading rights (KAN-872)', () => {
  const ENTRIES = ['/stock', '/sales', '/valuations', '/planner', '/aftersales', '/parts']
  const read = (module: ReadableModule['module'], unreadableCapabilities: string[] = []): ReadableModule => ({
    module, withPrices: true, unreadableCapabilities,
  })

  async function moduleEntries(readableModules: ReadableModule[], entitlements: string[] = ALL_ENTITLEMENTS) {
    renderShell(entitlements, readableModules)
    const nav = await screen.findByRole('navigation', { name: t('shell.sidebar.mainNavigation') })
    await within(nav).findByRole('link', { name: t('shell.nav.contacts') })
    const hrefs = within(nav).getAllByRole('link').map((link) => link.getAttribute('href'))
    // Contacts and vehicles are every role's, in every Betrieb.
    expect(hrefs).toEqual(expect.arrayContaining(['/contacts', '/vehicles']))
    return ENTRIES.filter((entry) => hrefs.includes(entry))
  }

  it('leaves out every entry of a module closed to the role', async () => {
    expect(await moduleEntries([read('stock'), read('workshop'), read('contacts'), read('vehicles')])).toEqual([
      '/stock', '/planner', '/aftersales', '/parts',
    ])
  })

  it('a role that reads only its own (the technician by default) is offered no module', async () => {
    expect(await moduleEntries([read('contacts'), read('vehicles')])).toEqual([])
  })

  it('a role reading part of the workshop (parts, the auditor by default) is offered no planner', async () => {
    const partly = read('workshop', ['planner', 'planner_resources', 'service_packages'])
    expect(await moduleEntries([partly, read('contacts'), read('vehicles')])).toEqual(['/aftersales', '/parts'])
  })

  it('the licence comes first: a right to read a module the Betrieb does not hold offers nothing', async () => {
    expect(await moduleEntries([read('stock'), read('sales'), read('workshop')], ['aftersales'])).toEqual([
      '/planner', '/aftersales', '/parts',
    ])
  })
})
