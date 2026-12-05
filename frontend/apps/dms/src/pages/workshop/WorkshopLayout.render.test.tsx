// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes, useLocation } from 'react-router-dom'
import { BreadcrumbProvider, type BreadcrumbSegment } from '@nexotec/ui-kit'
import i18n from '../../i18n'
import { renderWithProviders } from '../../test/renderWithProviders'
import { installFakeBackend } from '../../test/fakeBackend'
import { OldWorkshopAddress } from './OldWorkshopAddress'
import { WorkshopLayout } from './WorkshopLayout'
import { WORKSHOP_TABS, workshopTabPath } from './workshopTabs'

// KAN-963 — Verwaltung › Werkstatt as one page with tabs (KAN-910 criteria 13 to 15, 34
// and 37, built for this menu): the layout owns title and breadcrumb, the tabs are
// links, and the three old addresses redirect for good with query and anchor.

afterEach(() => {
  cleanup()
})

function Where() {
  const location = useLocation()
  return <output aria-label="address">{`${location.pathname}${location.search}${location.hash}`}</output>
}

function renderWorkshop(route: string) {
  installFakeBackend([])
  const crumbs: BreadcrumbSegment[][] = []
  renderWithProviders(
    <BreadcrumbProvider value={(segments) => crumbs.push(segments)}>
      <Where />
      <Routes>
        <Route path="/administration/workshop" element={<WorkshopLayout />}>
          <Route index element={<OldWorkshopAddress />} />
          {WORKSHOP_TABS.map((tab) => (
            <Route key={tab.id} path={tab.id} element={<p>{`screen of ${tab.id}`}</p>} />
          ))}
        </Route>
        <Route path="/administration/labour-rates" element={<OldWorkshopAddress />} />
        <Route path="/administration/service-catalogue" element={<OldWorkshopAddress />} />
        <Route path="/administration/planner-resources" element={<OldWorkshopAddress />} />
      </Routes>
    </BreadcrumbProvider>,
    { route },
  )
  return { crumbs }
}

const address = () => screen.getByRole('status', { name: 'address' }).textContent

describe('Verwaltung › Werkstatt (KAN-963)', () => {
  it('owns the one title and shows the tabs as links, the open one marked', async () => {
    const { crumbs } = renderWorkshop('/administration/workshop/article-groups')
    expect(await screen.findByRole('heading', { level: 2, name: i18n.t('workshopAdmin.title') })).toBeInTheDocument()
    expect(screen.getAllByRole('heading', { level: 2 })).toHaveLength(1)
    const bar = screen.getByRole('navigation', { name: i18n.t('workshopAdmin.title') })
    const links = within(bar).getAllByRole('link')
    expect(links.map((link) => link.textContent)).toEqual(WORKSHOP_TABS.map((tab) => i18n.t(tab.labelKey)))
    expect(links.map((link) => link.getAttribute('href'))).toEqual(WORKSHOP_TABS.map((tab) => workshopTabPath(tab.id)))
    expect(links.filter((link) => link.getAttribute('aria-current') === 'page').map((link) => link.textContent)).toEqual([
      i18n.t('workshopAdmin.tabs.articleGroups'),
    ])
    // Pages, not panels (KAN-910 criterion 15).
    expect(screen.queryByRole('tab')).toBeNull()
    expect(screen.getByText('screen of article-groups')).toBeInTheDocument()
    // Group › menu › tab; none of them a link (criterion 37).
    await waitFor(() =>
      expect(crumbs.at(-1)).toEqual([
        i18n.t('shell.nav.administration'),
        i18n.t('workshopAdmin.title'),
        i18n.t('workshopAdmin.tabs.articleGroups'),
      ]),
    )
  })

  it('opens another tab at its own address and renames the breadcrumb', async () => {
    const { crumbs } = renderWorkshop('/administration/workshop/labour-rates')
    await userEvent.click(await screen.findByRole('link', { name: i18n.t('workshopAdmin.tabs.parts') }))
    expect(await screen.findByText('screen of parts')).toBeInTheDocument()
    expect(address()).toBe('/administration/workshop/parts')
    expect(screen.getByRole('link', { name: i18n.t('workshopAdmin.tabs.parts') })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('link', { name: i18n.t('workshopAdmin.tabs.labourRates') })).not.toHaveAttribute('aria-current')
    await waitFor(() => expect(crumbs.at(-1)?.at(-1)).toBe(i18n.t('workshopAdmin.tabs.parts')))
  })

  it("opens the menu's own address on its first tab", async () => {
    renderWorkshop('/administration/workshop')
    expect(await screen.findByText('screen of labour-rates')).toBeInTheDocument()
    expect(address()).toBe('/administration/workshop/labour-rates')
  })

  it('keeps the tab marked and named when the address ends in a slash', async () => {
    const { crumbs } = renderWorkshop('/administration/workshop/parts/')
    expect(await screen.findByText('screen of parts')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: i18n.t('workshopAdmin.tabs.parts') })).toHaveAttribute('aria-current', 'page')
    await waitFor(() => expect(crumbs.at(-1)?.at(-1)).toBe(i18n.t('workshopAdmin.tabs.parts')))
  })

  it.each([
    ['/administration/labour-rates', 'labour-rates'],
    ['/administration/service-catalogue', 'service-catalogue'],
    ['/administration/planner-resources', 'planner-resources'],
  ])('redirects the old address %s to its tab, with query and anchor', async (old, tab) => {
    renderWorkshop(`${old}?from=notification&x=1#rates`)
    expect(await screen.findByText(`screen of ${tab}`)).toBeInTheDocument()
    expect(address()).toBe(`/administration/workshop/${tab}?from=notification&x=1#rates`)
  })
})
