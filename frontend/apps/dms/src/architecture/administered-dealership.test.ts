/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts.
import { existsSync, readFileSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

// KAN-910 criterion 18: every Verwaltung layout and page, and every section it is built of,
// reads the Betrieb it administers from `shared/useAdministeredDealership.ts` — never the
// session's `activeDealership`. For a dealer both are the same Betrieb; for a Nexotec employee
// with a customer's Betrieb open (KAN-914 part 2) they differ, and a screen that asked the
// session would write to the wrong one. What is read here: every page App.tsx routes under the Verwaltung guard,
// and every file those pages import from `modules/admin/` and `shared/`.

const SRC = join(dirname(fileURLToPath(import.meta.url)), '..')
const app = readFileSync(join(SRC, 'App.tsx'), 'utf8')

/** The one hook that turns the session's Betrieb into the administered one. */
const THE_HOOK = 'shared/useAdministeredDealership.ts'

/** Hooks a module's screens use too. They follow the signed-in Betrieb unless they are given
 *  one; a Verwaltung screen gives the administered one. */
const SHARED_HOOKS: Record<string, RegExp> = {
  'modules/contact/hooks/useContactGroups.ts': /useContactGroups\(\)/,
  'shared/address/useAddressAutocompleteConfig.ts': /useAddressAutocompleteConfig\(\)/,
}

function resolve(from: string, spec: string): string | null {
  const base = join(dirname(from), spec)
  return [`${base}.tsx`, `${base}.ts`, join(base, 'index.ts')].find((path) => existsSync(path)) ?? null
}

/** The files a Verwaltung screen is made of. */
function administrationFiles(): string[] {
  const start = app.indexOf('<Route element={<RequireBetriebsAdmin />}>')
  const end = app.indexOf('path="/mail-link/callback"')
  expect(start).toBeGreaterThan(-1)
  expect(end).toBeGreaterThan(start)
  const names = new Set([...app.slice(start, end).matchAll(/element=\{<(\w+) /g)].map((m) => m[1]))
  const queue = [...names].flatMap((name) => {
    const path = new RegExp(`const ${name} = lazyPage\\(\\s*\\(\\) => import\\('\\./([^']+)'\\)`).exec(app)?.[1]
    return path ? [join(SRC, `${path}.tsx`)] : []
  })
  expect(queue.length).toBeGreaterThan(20)
  const seen = new Set(queue)
  while (queue.length > 0) {
    const file = queue.pop()!
    for (const [, spec] of readFileSync(file, 'utf8').matchAll(/from '(\.[^']+)'/g)) {
      const target = resolve(file, spec)
      if (target && /^(modules\/admin|shared)\//.test(relative(SRC, target)) && !seen.has(target)) {
        seen.add(target)
        queue.push(target)
      }
    }
  }
  return [...seen].map((path) => relative(SRC, path)).sort()
}

describe('a Verwaltung screen administers one Betrieb, named by one hook (KAN-910 criterion 18)', () => {
  const files = administrationFiles()

  it('reads the pages and the sections they are built of', () => {
    expect(files).toEqual(
      expect.arrayContaining([
        'modules/admin/pages/administration/AdministrationMenuLayout.tsx',
        'modules/admin/pages/administration/AdvancedPage.tsx',
        'modules/admin/pages/administration/BusinessAddressPage.tsx',
        'modules/admin/pages/administration/CompanyDataPage.tsx',
        'modules/admin/components/businessProfile/BusinessProfileSection.tsx',
        'modules/admin/components/BindLocationModal.tsx',
        'modules/admin/components/business/CopyConfigurationSection.tsx',
      ]),
    )
  })

  it("none reads the session's active Betrieb itself", () => {
    const offenders = files.filter((file) => file !== THE_HOOK && !(file in SHARED_HOOKS) && /\bactiveDealership\b/.test(readFileSync(join(SRC, file), 'utf8')))
    expect(offenders).toEqual([])
  })

  it('a hook shared with the modules is given the administered Betrieb', () => {
    const offenders = files
      .filter((file) => !(file in SHARED_HOOKS))
      .flatMap((file) => {
        const source = readFileSync(join(SRC, file), 'utf8')
        return Object.values(SHARED_HOOKS).flatMap((bare) => (bare.test(source) ? [`${file}: ${bare.source}`] : []))
      })
    expect(offenders).toEqual([])
  })

  // KAN-914 (the open point of 25.12.): the address search is every address form's, the contact's
  // included. It takes the Betrieb as a prop, and a Verwaltung screen passes the one it administers.
  it('an address search in Verwaltung names the administered Betrieb', () => {
    const fields = files.flatMap((file) =>
      [...readFileSync(join(SRC, file), 'utf8').matchAll(/<AddressSearchField\b[^>]*/g)].map(([tag]) => `${file}: ${/\bdealershipId=\{/.test(tag)}`),
    )
    expect(fields).toEqual(['modules/admin/components/business/AddressesSection.tsx: true', 'modules/admin/components/locations/LocationSections.tsx: true'])
  })
})
