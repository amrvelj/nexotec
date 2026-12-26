/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts.
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import {
  ADMINISTRATION_ENTRIES,
  ADMINISTRATION_MENUS,
  ADVANCED_MENU,
  administrationTabPath,
  ADVANCED_SECTIONS,
} from '../shared/administrationMenus'

// KAN-910 criteria 13 to 15, 19 and 36 (Dealer Administration, revision 1.3; ADR-266; FR-A-57,
// FR-A-60). Every menu of «Verwaltung» is one layout route whose tabs are pages. The layout's
// render test builds its own route table, so what `App.tsx` really routes is read here: every
// tab of `shared/administrationMenus.ts` is a child route of its menu's layout, no tab's page
// brings a page title or a breadcrumb of its own — the layout owns both — and nothing in the
// app still links to an address a screen had before. The last menu, «Erweitert» (PR-3, criteria
// 21 and 24), is an overview whose sections are pages beneath it; the same is held for them.
// The redirects themselves: `components/MovedAddress.render.test.tsx`.

const SRC = join(dirname(fileURLToPath(import.meta.url)), '..')
const app = readFileSync(join(SRC, 'App.tsx'), 'utf8')

/** The page file App.tsx loads under this name. */
const pageFile = (name: string) => {
  const path = new RegExp(`const ${name} = lazyPage\\(\\s*\\(\\) => import\\('\\./([^']+)'\\)`).exec(app)?.[1]
  expect(path, `${name}: a lazyPage of App.tsx`).toBeDefined()
  return `${path}.tsx`
}

function menuRoute(path: string) {
  const start = app.indexOf(`<Route path="${path}" element={<AdministrationMenuLayout />}>`)
  expect(start, `${path}: a layout route`).toBeGreaterThan(-1)
  const layout = app.slice(start, app.indexOf('</Route>', start))
  const children = [...layout.matchAll(/<Route path="([^"]+)" element=\{<(\w+) \/>\} \/>/g)].map((m) => ({ path: m[1], page: m[2] }))
  return { layout, children }
}

describe.each(ADMINISTRATION_MENUS.map((menu) => [menu.id, menu] as const))('the menu «%s» in App.tsx', (_id, menu) => {
  const { layout, children } = menuRoute(menu.path)
  const tabs = children.filter((child) => !child.path.includes('/'))
  const beneath = children.filter((child) => child.path.includes('/'))

  it('routes every tab as a child of the layout, in the order of the tabs, and nothing else', () => {
    expect(tabs.map((child) => child.path)).toEqual(menu.tabs.map((tab) => tab.id))
    // A page beneath a tab (a location's detail) belongs to one of the tabs.
    for (const { path } of beneath) expect(menu.tabs.map((tab) => tab.id)).toContain(path.split('/')[0])
  })

  it("sends the menu's own address on to its first tab", () => {
    expect(layout).toContain(`<Route index element={<MovedAddress to="${administrationTabPath(menu, menu.tabs[0])}" />} />`)
  })

  it("leaves the page title and the breadcrumb to the layout: no tab's page has its own", () => {
    const offenders: string[] = []
    for (const { page } of tabs) {
      const source = readFileSync(join(SRC, pageFile(page)), 'utf8')
      if (/useSetBreadcrumb\(/.test(source)) offenders.push(`${page}: useSetBreadcrumb`)
      if (/<Title order=\{[12]\}/.test(source)) offenders.push(`${page}: a page title`)
    }
    expect(offenders).toEqual([])
  })
})

describe('«Verwaltung» as a whole', () => {
  it("nests a location's detail page under the Standorte tab, the one page beneath a tab", () => {
    const beneath = ADMINISTRATION_MENUS.flatMap((menu) => menuRoute(menu.path).children.filter((child) => child.path.includes('/')))
    expect(beneath).toEqual([{ path: 'locations/:locationId', page: 'LocationDetailPage' }])
  })

  // Criterion 19 (FR-A-60): a sixth menu for a dealer is a change of the specification first.
  it('holds at most five menus, «Erweitert» the last', () => {
    expect(ADMINISTRATION_ENTRIES.length).toBeLessThanOrEqual(5)
    expect(ADMINISTRATION_ENTRIES.map((menu) => menu.id)).toEqual(['business', 'sales', 'workshop', 'advanced'])
  })
})

describe('«Erweitert» in App.tsx (criteria 21 and 24)', () => {
  const start = app.indexOf(`<Route path="${ADVANCED_MENU.path}">`)
  const rest = app.slice(start)
  // Two levels: the overview at the menu's own address, and the section layout with the sections.
  const layoutStart = rest.indexOf('<Route element={<AdvancedSectionLayout />}>')
  const layout = rest.slice(layoutStart, rest.indexOf('</Route>', layoutStart))
  const children = [...layout.matchAll(/<Route path="([^"]+)" element=\{<(\w+) \/>\} \/>/g)].map((m) => ({ path: m[1], page: m[2] }))

  it("shows the overview at the menu's own address", () => {
    expect(start).toBeGreaterThan(-1)
    expect(layoutStart).toBeGreaterThan(-1)
    expect(rest.slice(0, layoutStart)).toContain('<Route index element={<AdvancedPage />} />')
  })

  it('routes every section beneath the section layout, in the order of the cards, and nothing else', () => {
    expect(children.map((child) => child.path)).toEqual(ADVANCED_SECTIONS.map((section) => section.id))
  })

  it("leaves the title, the way back and the breadcrumb to the layout: no section's page has its own", () => {
    const offenders: string[] = []
    for (const { page } of children) {
      const source = readFileSync(join(SRC, pageFile(page)), 'utf8')
      // «Integrationen» shares its file with the platform's «Anbieter»: read the one component.
      const at = source.indexOf(`export function ${page}(`)
      const next = source.indexOf('\nexport ', at + 1)
      const component = source.slice(at, next === -1 ? undefined : next)
      if (/useSetBreadcrumb\(/.test(component)) offenders.push(`${page}: useSetBreadcrumb`)
      if (/<Title order=\{[12]\}/.test(component)) offenders.push(`${page}: a page title`)
    }
    expect(offenders).toEqual([])
  })
})

describe('the addresses the screens had before (FR-A-57)', () => {
  const OLD = /['"`]\/administration\/(?:users|locations|contact-groups|texts|publishing|labour-rates|service-catalogue|planner-resources|business|setup|branding|letterhead|support-sessions|ai|mail|number-ranges|settings|export|integrations)(?=['"`/?#$])(?!\/(?:company|locations|users|contact-groups|texts))/

  function sources(dir: string): string[] {
    return readdirSync(dir).flatMap((name) => {
      const path = join(dir, name)
      if (statSync(path).isDirectory()) return name === 'test' || name === 'architecture' ? [] : sources(path)
      return /\.(ts|tsx)$/.test(name) && !/\.test\.tsx?$/.test(name) && !name.endsWith('.d.ts') ? [path] : []
    })
  }

  it('are redirects only: no screen links to one', () => {
    expect(existsSync(join(SRC, 'shared', 'administrationMenus.ts'))).toBe(true)
    // The files that name them on purpose: the router's redirects, the menu whose address is a menu's
    // still, and the map that answers the checklist's `/administration/settings/<area>` (criterion 29).
    const allowed = new Set(['App.tsx', 'shared/administrationMenus.ts', 'shared/settingScreens.ts'])
    const offenders = sources(SRC)
      .map((path) => ({ rel: relative(SRC, path), text: readFileSync(path, 'utf8') }))
      .filter(({ rel }) => !allowed.has(rel))
      .flatMap(({ rel, text }) =>
        text.split('\n').flatMap((line, i) => (OLD.test(line) ? [`${rel}:${i + 1}: ${line.trim()}`] : [])),
      )
    expect(offenders).toEqual([])
  })
})

// A sentence that sends the user to a tab names its menu too («Verwaltung › Betrieb › Standardtexte»): the
// sidebar has no entry for the tab itself. KAN-1329's texts came from the time before the menus.
describe.each(['de', 'fr', 'it', 'en'])('the ways the %s texts name', (language) => {
  const locale = join(SRC, 'i18n', 'locales', language)
  const nav = (JSON.parse(readFileSync(join(locale, 'shell.json'), 'utf8')) as { nav: Record<string, string> }).nav
  const label = (key: string) => {
    if (!key.startsWith('shell.nav.')) return undefined
    const words = nav[key.slice('shell.nav.'.length)]
    expect(words, key).toBeTruthy()
    return words
  }

  it('lead to a tab of «Verwaltung» through its menu, and to a section through «Erweitert»', () => {
    const menus = ADMINISTRATION_ENTRIES.map((menu) => label(menu.labelKey))
    const pages = [...ADMINISTRATION_MENUS.flatMap((menu) => menu.tabs), ...ADVANCED_SECTIONS]
    const tabs = pages.map((page) => label(page.labelKey)).filter((words) => words && !menus.includes(words))
    expect(tabs.length).toBeGreaterThan(5)
    const offenders = readdirSync(locale).flatMap((file) =>
      readFileSync(join(locale, file), 'utf8')
        .split('\n')
        .flatMap((line, i) => (tabs.some((tab) => line.includes(`${nav.administration} › ${tab}`)) ? [`${file}:${i + 1}: ${line.trim()}`] : [])),
    )
    expect(offenders).toEqual([])
  })
})
