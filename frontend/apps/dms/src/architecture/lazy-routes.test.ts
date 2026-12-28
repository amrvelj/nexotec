/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

// KAN-233: every screen but the sign-in is fetched when its route is first
// opened. One static page import in App.tsx — or in one of the eager modules
// listed below — silently puts that screen, and every library only it uses,
// back into the first download. The build would still pass; this does not.
// It reads those files' own import lines only: a page reached through a
// further module, or re-exported with `export … from`, is not seen — the
// build output's chunk list remains the full check.

const SRC = join(dirname(fileURLToPath(import.meta.url)), '..')
const read = (path: string) => readFileSync(join(SRC, path), 'utf-8')

// What the entry chunk loads before any route: the sign-in, the session
// guard, the entitlement gate, the auth provider and the shell.
const EAGER_PAGES = ['LoginPage']
const EAGER_MODULES = [
  'App.tsx',
  'modules/account/components/LoginPage.tsx',
  'shared/routes/ProtectedRoute.tsx',
  'shared/routes/RequireEntitlement.tsx',
  // KAN-910: the Verwaltung guard and the moved-address redirect are route
  // elements of App.tsx, so they load with it and must not import a page.
  'shared/routes/RequireBetriebsAdmin.tsx',
  'shared/routes/MovedAddress.tsx',
  // KAN-872: the reading guard, and the refusal page it shares with the one above.
  'shared/routes/RequireModuleRead.tsx',
  'shared/routes/ScreenRefusal.tsx',
  // KAN-1706: around both shells' screens, so it loads with them.
  'shared/commissioning/CommissioningBounds.tsx',
  'auth/AuthContext.tsx',
  'layout/DmsShell.tsx',
  'layout/RouteSuspense.tsx',
]

const STATIC_PAGE_IMPORT = /^import\s[^;]*?from\s+'((?:\.\.?\/)+(?:[\w-]+\/)*pages\/[^']+)'/gm

function staticPageImports(source: string): string[] {
  return [...source.matchAll(STATIC_PAGE_IMPORT)].map((m) => m[1])
}

// The sign-in comes through its module's door (KAN-636 step 6), so its import
// line names a page and no pages/ folder: every …Page a door hands over.
const DOOR_IMPORT = /^import\s+\{([^}]*)\}\s+from\s+'(?:\.\.?\/)+modules\/[\w-]+'/gm

function pagesThroughDoors(source: string): string[] {
  return [...source.matchAll(DOOR_IMPORT)].flatMap((m) => [...m[1].matchAll(/\w*Page\b/g)].map(([name]) => name))
}

describe('route screens load on demand', () => {
  it('App.tsx imports no page statically but the sign-in', () => {
    const app = read('App.tsx')
    expect(staticPageImports(app)).toEqual([])
    expect(pagesThroughDoors(app)).toEqual(EAGER_PAGES)
    // Not vacuous: the routes are there, through lazyPage — a module's pages
    // included (src/modules/<module>/pages/, ADR-161).
    expect((app.match(/lazyPage\(\(\) => import\('\.\/(?:modules\/[\w-]+\/)?pages\//g) ?? []).length).toBeGreaterThan(20)
  })

  it('no module the entry chunk always loads imports a page', () => {
    const offenders = EAGER_MODULES.filter((path) => path !== 'App.tsx').flatMap((path) =>
      [...staticPageImports(read(path)), ...pagesThroughDoors(read(path))].map((page) => `${path}: ${page}`),
    )
    expect(offenders).toEqual([])
  })

  it("the shell's outlet renders under RouteSuspense", () => {
    expect(read('App.tsx')).toMatch(/<RouteSuspense fill=\{false\}>\s*<Outlet \/>\s*<\/RouteSuspense>/)
  })

  it('the pattern matches the import shapes it exists to stop', () => {
    expect(staticPageImports("import { StockListPage } from './pages/StockListPage'")).toEqual(['./pages/StockListPage'])
    expect(staticPageImports("import { AccountLayout } from './pages/account/AccountLayout'")).toEqual([
      './pages/account/AccountLayout',
    ])
    expect(staticPageImports("import { X } from '../../pages/ContactDetailPage'")).toEqual(['../../pages/ContactDetailPage'])
    expect(staticPageImports("import { ValuationsListPage } from './modules/valuation/pages/ValuationsListPage'")).toEqual([
      './modules/valuation/pages/ValuationsListPage',
    ])
    expect(staticPageImports("const X = lazyPage(() => import('./pages/X'), 'X')")).toEqual([])
    expect(pagesThroughDoors("import { LoginPage, AuthScreen } from './modules/account'\nimport { A as StockPage } from '../modules/stock'")).toEqual([
      'LoginPage',
      'StockPage',
    ])
  })
})
