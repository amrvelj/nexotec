// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes, useLocation } from 'react-router-dom'
import { BreadcrumbProvider, useSetBreadcrumb, type BreadcrumbSegment } from '@nexotec/ui-kit'
import i18n from '../../../../i18n'
import { MovedAddress } from '../../../../shared/routes/MovedAddress'
import { ADMINISTRATION_MENUS, administrationTabPath, NEXOTEC_MENUS } from '../../../../shared/administrationMenus'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend } from '../../../../test/fakeBackend'
import { AdministrationMenuLayout } from './AdministrationMenuLayout'

// KAN-910 criteria 13 to 16 and 37 — a menu of Verwaltung as one page with tabs (first built
// for «Werkstatt», KAN-963): the layout owns title, subtitle and breadcrumb, the tabs are
// links, a menu with one tab names it as a heading instead, and a page beneath a tab names
// itself. The old addresses: shared/routes/MovedAddress.render.test.tsx.

afterEach(() => {
  cleanup()
})

function Where() {
  const location = useLocation()
  return <output aria-label="address">{`${location.pathname}${location.search}${location.hash}`}</output>
}

/** Stands in for a page beneath a tab: it registers its own breadcrumb, as a location's detail does. */
function Beneath() {
  useSetBreadcrumb(['its', 'own', 'breadcrumb'])
  return <p>a page beneath the tab</p>
}

function renderMenus(route: string, entitlements: string[] = ALL_ENTITLEMENTS, accessRoles = ['sales']) {
  installFakeBackend([
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: {
          id: 'user-1', dealershipId: 'd-1', firstName: 'Anna', lastName: 'Chef', email: 'anna@example.ch',
          phone: null, role: 'gm', accessRoles, isDealerManager: true,
          employmentStatus: 'active', authIdentityId: 'auth-1', status: 'active', version: 1,
          createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
        },
        activeDealership: { id: 'd-1', legalName: 'Garage Muster AG', status: 'active' },
        memberships: [{ id: 'd-1', legalName: 'Garage Muster AG' }],
        entitlements,
        isActiveDealershipManager: true,
      }),
    },
  ])
  const crumbs: BreadcrumbSegment[][] = []
  renderWithProviders(
    <BreadcrumbProvider value={(segments) => crumbs.push(segments)}>
      <Where />
      <Routes>
        {[...ADMINISTRATION_MENUS, ...NEXOTEC_MENUS].map((menu) => (
          <Route key={menu.id} path={menu.path} element={<AdministrationMenuLayout />}>
            <Route index element={<MovedAddress to={administrationTabPath(menu, menu.tabs[0])} />} />
            {menu.tabs.map((tab) => (
              <Route key={tab.id} path={tab.id} element={<p>{`screen of ${tab.id}`}</p>} />
            ))}
            <Route path="locations/:locationId" element={<Beneath />} />
          </Route>
        ))}
      </Routes>
    </BreadcrumbProvider>,
    { route },
  )
  return { crumbs }
}

const address = () => screen.getByRole('status', { name: 'address' }).textContent
const german = (key: string) => i18n.getFixedT('de')(key)

describe('the menus with several tabs', () => {
  it.each([
    ['business', 'Betrieb', ['Adresse und Kontakt', 'Standorte', 'Benutzer', 'Leserechte', 'Kontaktgruppen', 'Standardtexte']],
    ['workshop', 'Werkstatt', ['Stundenansätze', 'Servicekatalog', 'Planer-Ressourcen', 'Artikelgruppen', 'Teile']],
  ])('«%s» owns the one title and shows its tabs as links, the open one marked', async (id, title, labels) => {
    const menu = ADMINISTRATION_MENUS.find((m) => m.id === id)!
    const open = menu.tabs[2]
    const { crumbs } = renderMenus(administrationTabPath(menu, open))
    const bar = await screen.findByRole('navigation', { name: title })
    expect(screen.getAllByRole('heading').map((h) => `${h.tagName} ${h.textContent}`)).toEqual([`H1 ${title}`])
    expect(screen.getByText(german(menu.subtitleKey))).toBeInTheDocument()
    const links = within(bar).getAllByRole('link')
    expect(links.map((link) => link.textContent)).toEqual(labels)
    expect(links.map((link) => link.getAttribute('href'))).toEqual(menu.tabs.map((tab) => administrationTabPath(menu, tab)))
    expect(links.filter((link) => link.getAttribute('aria-current') === 'page').map((link) => link.textContent)).toEqual([labels[2]])
    // Pages, not panels (criterion 15).
    expect(screen.queryByRole('tab')).toBeNull()
    expect(screen.getByText(`screen of ${open.id}`)).toBeInTheDocument()
    // Group › menu › tab; none of them a link (criterion 37).
    await waitFor(() => expect(crumbs.at(-1)).toEqual(['Verwaltung', title, labels[2]]))
  })

  it('opens another tab at its own address and renames the breadcrumb', async () => {
    const { crumbs } = renderMenus('/administration/business/company')
    await userEvent.click(await screen.findByRole('link', { name: 'Benutzer' }))
    expect(await screen.findByText('screen of users')).toBeInTheDocument()
    expect(address()).toBe('/administration/business/users')
    expect(screen.getByRole('link', { name: 'Benutzer' })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('link', { name: 'Adresse und Kontakt' })).not.toHaveAttribute('aria-current')
    await waitFor(() => expect(crumbs.at(-1)).toEqual(['Verwaltung', 'Betrieb', 'Benutzer']))
  })

  it('keeps the tab marked and named when the address ends in a slash', async () => {
    const { crumbs } = renderMenus('/administration/workshop/parts/')
    expect(await screen.findByRole('link', { name: 'Teile' })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByText('screen of parts')).toBeInTheDocument()
    await waitFor(() => expect(crumbs.at(-1)?.at(-1)).toBe('Teile'))
  })
})

describe('a menu with one tab (criterion 16)', () => {
  // KAN-1628: Verkauf has two tabs since «Bestand»; the menu with one tab for a Betrieb's user is
  // Nexotec's «Inhalte», whose other tabs are staff's. (The old case passed only while the session
  // had not loaded yet, before its entitlements showed the second tab.)
  it('shows no tab bar and names the tab as the section heading under the page title', async () => {
    renderMenus('/platform/content/reference')
    expect(await screen.findByText('screen of reference')).toBeInTheDocument()
    await waitFor(() =>
      expect(screen.getAllByRole('heading').map((h) => `${h.tagName} ${h.textContent}`)).toEqual(['H1 Inhalte', 'H2 Referenzdaten']),
    )
    expect(screen.queryByRole('navigation')).toBeNull()
  })

  it('a menu of two tabs shows them as its bar: Verkauf with «Veröffentlichung» and «Bestand» (KAN-1628)', async () => {
    const { crumbs } = renderMenus('/administration/sales/publishing')
    const bar = await screen.findByRole('navigation', { name: 'Verkauf' })
    expect(within(bar).getAllByRole('link').map((link) => link.textContent)).toEqual(['Veröffentlichung', 'Bestand'])
    expect(screen.getByText('screen of publishing')).toBeInTheDocument()
    await waitFor(() => expect(crumbs.at(-1)).toEqual(['Verwaltung', 'Verkauf', 'Veröffentlichung']))
  })

  // The sidebar does not offer the menu then (`DmsShell.entitlements.render.test.tsx`); the
  // address still opens the screen, and its API answers for itself (FR-A-59).
  it.each([
    ['/administration/sales/publishing', [], 'Verkauf', 'Veröffentlichung'],
    ['/administration/workshop/parts', ['sales'], 'Werkstatt', 'Teile'],
  ])('%s without its module: no tab bar, the page still named', async (route, entitlements, title, tab) => {
    renderMenus(route, entitlements)
    expect(await screen.findByRole('heading', { level: 2, name: tab })).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 1, name: title })).toBeInTheDocument()
    expect(screen.queryByRole('navigation')).toBeNull()
  })
})

describe("a page beneath a tab: a location's detail (criterion 16)", () => {
  it('stays under its tab and names itself in the breadcrumb', async () => {
    const { crumbs } = renderMenus('/administration/business/locations/loc-1')
    expect(await screen.findByText('a page beneath the tab')).toBeInTheDocument()
    expect(await screen.findByRole('link', { name: 'Standorte' })).toHaveAttribute('aria-current', 'page')
    expect(crumbs).toEqual([['its', 'own', 'breadcrumb']])
    // Back to the tab: the layout names the page again.
    await userEvent.click(screen.getByRole('link', { name: 'Standorte' }))
    await waitFor(() => expect(crumbs.at(-1)).toEqual(['Verwaltung', 'Betrieb', 'Standorte']))
  })
})

// PR-4 (criteria 31, 32 and 37): the menus of «Nexotec» are the same page.
describe('the menus of «Nexotec»', () => {
  it.each([
    ['dealerships', 'Betriebe', ['Alle Betriebe', 'Betrieb aufnehmen', 'Betrieb beenden', 'Kontowiederherstellung']],
    ['content', 'Inhalte', ['Übersetzungen', 'Referenzdaten', 'Rechtstexte']],
  ])('«%s» shows staff its tabs under «Nexotec»', async (id, title, labels) => {
    const menu = NEXOTEC_MENUS.find((m) => m.id === id)!
    const { crumbs } = renderMenus(administrationTabPath(menu, menu.tabs[1]), ALL_ENTITLEMENTS, ['platform_admin'])
    const bar = await screen.findByRole('navigation', { name: title })
    await waitFor(() => expect(within(bar).getAllByRole('link').map((link) => link.textContent)).toEqual(labels))
    expect(within(bar).getByRole('link', { name: labels[1] })).toHaveAttribute('aria-current', 'page')
    expect(screen.getAllByRole('heading').map((h) => `${h.tagName} ${h.textContent}`)).toEqual([`H1 ${title}`])
    expect(screen.getByText(german(menu.subtitleKey))).toBeInTheDocument()
    await waitFor(() => expect(crumbs.at(-1)).toEqual(['Nexotec', title, labels[1]]))
  })

  it('shows a dealer user of «Inhalte» only the Referenzdaten, without a tab bar (KAN-471)', async () => {
    renderMenus('/platform/content/reference')
    expect(await screen.findByRole('heading', { level: 2, name: 'Referenzdaten' })).toBeInTheDocument()
    expect(screen.getByText('screen of reference')).toBeInTheDocument()
    expect(screen.queryByRole('navigation')).toBeNull()
    expect(screen.queryByText('Übersetzungen')).toBeNull()
  })
})

describe("a menu's own address", () => {
  it.each([...ADMINISTRATION_MENUS, ...NEXOTEC_MENUS].map((menu) => [menu.path, menu.tabs[0].id]))('%s opens its first tab, query and anchor kept', async (path, tab) => {
    renderMenus(`${path}?from=notification#section`)
    expect(await screen.findByText(`screen of ${tab}`)).toBeInTheDocument()
    expect(address()).toBe(`${path}/${tab}?from=notification#section`)
  })
})
