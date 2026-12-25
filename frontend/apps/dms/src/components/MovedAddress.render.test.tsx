// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { ADMINISTRATION_MENUS, administrationTabPath } from '../shared/administrationMenus'
import { MovedAddress } from './MovedAddress'

// KAN-910 criterion 34 (FR-A-57): every Verwaltung address a screen had before it became a
// tab of a menu leads on to the tab, for good, with its query string and anchor. The table is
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
}

const APP_SOURCE = readFileSync(join(__dirname, '..', 'App.tsx'), 'utf8')

function Where() {
  const { pathname, search, hash } = useLocation()
  return <output>{`${pathname}${search}${hash}`}</output>
}

afterEach(() => {
  cleanup()
})

describe('the addresses that became tabs (KAN-910 criterion 34)', () => {
  it('App.tsx redirects exactly these', () => {
    const routed = [...APP_SOURCE.matchAll(/<Route path="(\/administration\/[^"]+)" element=\{<MovedAddress to="([^"]+)" \/>\} \/>/g)]
    expect(Object.fromEntries(routed.map(([, from, to]) => [from, to]))).toEqual(MOVED)
  })

  it('each leads to a tab of a menu', () => {
    const tabs = new Set(ADMINISTRATION_MENUS.flatMap((menu) => menu.tabs.map((tab) => administrationTabPath(menu, tab))))
    expect(Object.values(MOVED).filter((to) => !tabs.has(to.replace('/:locationId', '')))).toEqual([])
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
