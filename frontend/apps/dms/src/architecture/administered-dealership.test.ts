/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts.
import { existsSync, readFileSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

// KAN-910 criterion 18: every Verwaltung layout and page, and every section it is built of,
// reads the Betrieb it administers from `shared/useAdministeredDealership.ts` — never the
// session's `activeDealership`. Today both are the same Betrieb; KAN-914 part 2 lets them
// differ by changing that one hook, and a screen that asked the session would then write to
// the wrong one. What is read here: every page App.tsx routes under the Verwaltung guard,
// and every file those pages import from `pages/`, `components/` and `hooks/`.

const SRC = join(dirname(fileURLToPath(import.meta.url)), '..')
const app = readFileSync(join(SRC, 'App.tsx'), 'utf8')

/** Hooks a module's screens use too. They follow the signed-in Betrieb unless they are given
 *  one; a Verwaltung screen gives the administered one. */
const SHARED_HOOKS: Record<string, RegExp> = {
  'hooks/useContactGroups.ts': /useContactGroups\(\)/,
  'hooks/useAddressAutocompleteConfig.ts': /useAddressAutocompleteConfig\(\)/,
}
/** A field of every address form, the contact's included: whether it offers suggestions, and
 *  the platform's browser key, follow the Betrieb the user is signed in to. It writes nothing. */
const SHARED_FIELDS = new Set(['components/AddressSearchField.tsx'])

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
      if (target && /^(pages|components|hooks)\//.test(relative(SRC, target)) && !seen.has(target)) {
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
        'pages/administration/AdministrationMenuLayout.tsx',
        'pages/administration/AdvancedPage.tsx',
        'pages/administration/BusinessAddressPage.tsx',
        'pages/administration/CompanyDataPage.tsx',
        'pages/businessProfile/BusinessProfileSection.tsx',
        'components/BindLocationModal.tsx',
        'components/business/CopyConfigurationSection.tsx',
      ]),
    )
  })

  it("none reads the session's active Betrieb itself", () => {
    const offenders = files.filter((file) => !(file in SHARED_HOOKS) && /\bactiveDealership\b/.test(readFileSync(join(SRC, file), 'utf8')))
    expect(offenders).toEqual([])
  })

  it('a hook shared with the modules is given the administered Betrieb', () => {
    const offenders = files
      .filter((file) => !(file in SHARED_HOOKS) && !SHARED_FIELDS.has(file))
      .flatMap((file) => {
        const source = readFileSync(join(SRC, file), 'utf8')
        return Object.values(SHARED_HOOKS).flatMap((bare) => (bare.test(source) ? [`${file}: ${bare.source}`] : []))
      })
    expect(offenders).toEqual([])
  })
})
