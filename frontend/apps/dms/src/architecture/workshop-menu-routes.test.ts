/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts.
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { OLD_WORKSHOP_ADDRESSES, WORKSHOP_TABS } from '../pages/workshop/workshopTabs'

// KAN-963 (ADR-266; Dealer Administration, revision 1.3; FR-A-57): the menu «Werkstatt» is
// one layout route whose tabs are pages. The layout's render test builds its own route
// table, so what `App.tsx` really routes is read here: every tab is a child route of the
// layout, every address a screen had before redirects, and no tab's page brings a page
// title or a breadcrumb of its own — the layout owns both.

const SRC = join(dirname(fileURLToPath(import.meta.url)), '..')
const app = readFileSync(join(SRC, 'App.tsx'), 'utf8')

const element = (name: string) => new RegExp(`const ${name} = lazyPage\\(\\(\\) => import\\('(\\./[^']+)'\\)`).exec(app)?.[1]

describe('the menu «Werkstatt» in App.tsx (KAN-963)', () => {
  const start = app.indexOf('<Route path="/administration/workshop" element={<WorkshopLayout />}>')
  const layout = app.slice(start, app.indexOf('</Route>', start))
  const children = [...layout.matchAll(/<Route path="([a-z-]+)" element=\{<(\w+) \/>\}/g)].map((m) => ({ path: m[1], page: m[2] }))

  it('routes every tab as a child of the layout, and nothing else', () => {
    expect(start).toBeGreaterThan(-1)
    expect(children.map((child) => child.path).sort()).toEqual(WORKSHOP_TABS.map((tab) => tab.id).sort())
    expect(layout).toContain('<Route index element={<OldWorkshopAddress />} />')
  })

  it('redirects every address a screen had before', () => {
    for (const old of Object.keys(OLD_WORKSHOP_ADDRESSES)) {
      expect(app, old).toContain(`<Route path="${old}" element={<OldWorkshopAddress />} />`)
    }
  })

  it("leaves the page title and the breadcrumb to the layout: no tab's page has its own", () => {
    expect(children).toHaveLength(WORKSHOP_TABS.length)
    const offenders: string[] = []
    for (const { page } of children) {
      const file = element(page)
      expect(file, page).toBeDefined()
      const source = readFileSync(join(SRC, `${file}.tsx`), 'utf8')
      if (/useSetBreadcrumb\(/.test(source)) offenders.push(`${page}: useSetBreadcrumb`)
      if (/<Title order=\{[12]\}/.test(source)) offenders.push(`${page}: a page title`)
      if (/activeDealership/.test(source)) offenders.push(`${page}: reads activeDealership itself (useAdministeredDealership)`)
    }
    expect(offenders).toEqual([])
  })
})
