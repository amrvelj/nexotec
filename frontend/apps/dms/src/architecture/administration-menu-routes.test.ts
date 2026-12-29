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
  NEXOTEC_ENTRIES,
  NEXOTEC_MENUS,
} from '../shared/administrationMenus'

// KAN-910 criteria 13 to 15, 19 and 36 (Dealer Administration, revision 1.3; ADR-266; FR-A-57,
// FR-A-60). Every menu of «Verwaltung» is one layout route whose tabs are pages. The layout's
// render test builds its own route table, so what `App.tsx` really routes is read here: every
// tab of `shared/administrationMenus.ts` is a child route of its menu's layout, no tab's page
// brings a page title or a breadcrumb of its own — the layout owns both — and nothing in the
// app still links to an address a screen had before. The last menu, «Erweitert» (PR-3, criteria
// 21 and 24), is an overview whose sections are pages beneath it; the same is held for them.
// PR-4 (criterion 31): the menus of «Nexotec» are read the same way; one without tabs is a page.
// The redirects themselves: `shared/routes/MovedAddress.render.test.tsx`.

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

describe.each([...ADMINISTRATION_MENUS, ...NEXOTEC_MENUS].map((menu) => [menu.path, menu] as const))('the menu %s in App.tsx', (_id, menu) => {
  const { layout, children } = menuRoute(menu.path)
  const tabs = children.filter((child) => !child.path.includes('/'))
  const beneath = children.filter((child) => child.path.includes('/'))

  it('routes every tab as a child of the layout, in the order of the tabs, and nothing else', () => {
    expect(tabs.map((child) => child.path)).toEqual(menu.tabs.map((tab) => tab.id))
    // A page beneath a tab (a location, a user) belongs to one of the tabs.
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
  it("nests a location's page under Standorte and a user's under Benutzer, the only pages beneath a tab", () => {
    const beneath = ADMINISTRATION_MENUS.flatMap((menu) => menuRoute(menu.path).children.filter((child) => child.path.includes('/')))
    expect(beneath).toEqual([
      { path: 'locations/:locationId', page: 'LocationDetailPage' },
      { path: 'users/:userId', page: 'UserDetailPage' },
    ])
  })

  // Criterion 19 (FR-A-60): a sixth menu for a dealer is a change of the specification first.
  it('holds at most five menus, «Erweitert» the last', () => {
    expect(ADMINISTRATION_ENTRIES.length).toBeLessThanOrEqual(5)
    expect(ADMINISTRATION_ENTRIES.map((menu) => menu.id)).toEqual(['business', 'sales', 'workshop', 'advanced'])
  })
})

describe('«Nexotec» as a whole (criterion 31)', () => {
  it('holds its five menus in the ruled order, outside the Betriebs-Admin\'s guard', () => {
    expect(NEXOTEC_ENTRIES.map((entry) => entry.path)).toEqual([
      '/platform/dealerships',
      '/platform/users',
      '/platform/providers',
      '/platform/content',
      '/platform/status',
    ])
    expect(NEXOTEC_MENUS.map((menu) => menu.path)).toEqual(['/platform/dealerships', '/platform/content'])
  })

  it('a menu without tabs is one page, which names itself after the menu under «Nexotec»', () => {
    const withTabs = new Set<string>(NEXOTEC_MENUS.map((menu) => menu.path))
    for (const { path, labelKey } of NEXOTEC_ENTRIES.filter((entry) => !withTabs.has(entry.path))) {
      const page = new RegExp(`<Route path="${path}" element=\\{<(\\w+) />\\} />`).exec(app)?.[1]
      expect(page, `${path}: a route`).toBeDefined()
      const source = readFileSync(join(SRC, pageFile(page!)), 'utf8')
      expect(source, path).toContain(`useSetBreadcrumb([t('shell.productName'), t('${labelKey}')])`)
      expect(source, path).toContain(`<PageTitle>{t('${labelKey}')}</PageTitle>`)
    }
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
  const OLD = /['"`]\/administration\/(?:users|locations|contact-groups|texts|publishing|labour-rates|service-catalogue|planner-resources|business|setup|branding|letterhead|support-sessions|ai|mail|number-ranges|settings|export|integrations|account-recovery)(?=['"`/?#$])(?!\/(?:company|locations|users|working-time|contact-groups|texts))/

  /** PR-4: staff's screens and the reference lists. An API path of the same name (`/platform/onboarding`)
   *  is a call's argument, so only a link or a navigation counts. */
  const OLD_NEXOTEC = /(?:\bto=|\bhref[=:]\s*|navigate\(|_PATH = |path: )\{?['"`](?:\/platform\/(?:onboarding|offboarding|translations|legal-documents)|\/settings\/reference)\b/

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
        text.split('\n').flatMap((line, i) => (OLD.test(line) || OLD_NEXOTEC.test(line) ? [`${rel}:${i + 1}: ${line.trim()}`] : [])),
      )
    expect(offenders).toEqual([])
  })

  it('the scan sees a link to an old address of staff\'s screens, not a call to the API', () => {
    expect(OLD_NEXOTEC.test(`<Link to="/platform/translations?key=x">`)).toBe(true)
    expect(OLD_NEXOTEC.test(`navigate('/settings/reference')`)).toBe(true)
    expect(OLD_NEXOTEC.test(`api.post('/platform/onboarding', body)`)).toBe(false)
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

  it('lead to a tab of «Nexotec» through its menu', () => {
    const { productName } = JSON.parse(readFileSync(join(locale, 'shell.json'), 'utf8')) as { productName: string }
    const ways = NEXOTEC_MENUS.flatMap((menu) => menu.tabs.map((tab) => ({ menu: label(menu.labelKey)!, tab: label(tab.labelKey)! })))
    expect(ways).toHaveLength(7)
    const offenders = readdirSync(locale).flatMap((file) =>
      readFileSync(join(locale, file), 'utf8')
        .split('\n')
        .flatMap((line, i) =>
          ways.some(({ menu, tab }) => line.includes(`› ${tab}`) && !line.includes(`${productName} › ${menu} › ${tab}`))
            ? [`${file}:${i + 1}: ${line.trim()}`]
            : [],
        ),
    )
    expect(offenders).toEqual([])
  })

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
