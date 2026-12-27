// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import {
  ADMINISTRATION_MENUS,
  ADVANCED_MENU,
  ADVANCED_SECTIONS,
  administrationTabPath,
  advancedSectionPath,
  NEXOTEC_MENUS,
} from '../administrationMenus'
import { MovedAddress } from './MovedAddress'

// KAN-910 criterion 34 (FR-A-57): every Verwaltung or Nexotec address a screen had before it became a
// tab of a menu or a section of «Erweitert» leads on to it, for good, with its query string and anchor. The table is
// the contract — a stored notification, a bookmark — so it is written out here, and held to
// what App.tsx routes: a redirect removed or pointed elsewhere fails.

const MOVED: Record<string, string> = {
  '/administration/locations': '/administration/business/locations',
  '/administration/locations/:locationId': '/administration/business/locations/:locationId',
  '/administration/users': '/administration/business/users',
  '/administration/contact-groups': '/administration/business/contact-groups',
  '/administration/texts': '/administration/business/texts',
  '/administration/publishing': '/administration/sales/publishing',
  '/administration/labour-rates': '/administration/workshop/labour-rates',
  '/administration/planner-resources': '/administration/workshop/planner-resources',
  '/administration/service-catalogue': '/administration/workshop/service-catalogue',
  // PR-3: the entries that became sections of «Erweitert». The list of setting areas is gone
  // (criterion 28); an area's own address is the checklist's, `shared/routes/SettingsAreaAddress.tsx`.
  '/administration/setup': '/administration/advanced/setup',
  '/administration/number-ranges': '/administration/advanced/number-ranges',
  '/administration/export': '/administration/advanced/export',
  '/administration/support-sessions': '/administration/advanced/support-sessions',
  '/administration/branding': '/administration/advanced/branding',
  '/administration/letterhead': '/administration/advanced/letterhead',
  '/administration/integrations': '/administration/advanced/integrations',
  '/administration/mail': '/administration/advanced/mail',
  '/administration/ai': '/administration/advanced/ai',
  '/administration/settings': '/administration/advanced',
  // PR-4: staff's entries that became tabs of a «Nexotec» menu, and the reference lists every role reads.
  '/administration/account-recovery': '/platform/dealerships/account-recovery',
  '/platform/onboarding': '/platform/dealerships/onboarding',
  '/platform/offboarding': '/platform/dealerships/offboarding',
  '/platform/translations': '/platform/content/translations',
  '/platform/legal-documents': '/platform/content/legal-documents',
  '/settings/reference': '/platform/content/reference',
}

const APP_SOURCE = readFileSync(join(__dirname, '..', '..', 'App.tsx'), 'utf8')

function Where() {
  const { pathname, search, hash } = useLocation()
  return <output>{`${pathname}${search}${hash}`}</output>
}

afterEach(() => {
  cleanup()
})

describe('the addresses that became tabs and sections (KAN-910 criterion 34)', () => {
  it('App.tsx redirects exactly these', () => {
    const routed = [...APP_SOURCE.matchAll(/<Route path="(\/(?:administration|platform|settings)\/[^"]+)" element=\{<MovedAddress to="([^"]+)" \/>\} \/>/g)]
    expect(Object.fromEntries(routed.map(([, from, to]) => [from, to]))).toEqual(MOVED)
  })

  it('each leads to a tab of a menu, to «Erweitert» or to a section of it', () => {
    const pages = new Set([
      ...[...ADMINISTRATION_MENUS, ...NEXOTEC_MENUS].flatMap((menu) => menu.tabs.map((tab) => administrationTabPath(menu, tab))),
      ADVANCED_MENU.path,
      ...ADVANCED_SECTIONS.map(advancedSectionPath),
    ])
    expect(Object.values(MOVED).filter((to) => !pages.has(to.replace('/:locationId', '')))).toEqual([])
  })

  it.each(Object.entries(MOVED))('%s → %s, with query, anchor and the record it names', (from, to) => {
    const id = '018f2b6a-0000-7000-8000-000000000001'
    render(
      <MemoryRouter initialEntries={[`${from.replace(':locationId', id)}?from=notification&x=1#hours`]}>
        <Routes>
          <Route path={from} element={<MovedAddress to={to} />} />
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>,
    )
    expect(screen.getByRole('status')).toHaveTextContent(`${to.replace(':locationId', id)}?from=notification&x=1#hours`)
  })
})
