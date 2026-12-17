import { expect, test, type Page } from '@playwright/test'

import { contact, contactPage } from '../src/test/fixtures'
import { serveStaffSession } from './fixtures'

// KAN-1158 — what a column toggle costs the grid, in a real browser. Profiled
// the way React's Profiler sees it: a stand-in for the DevTools hook (React
// reports every commit to it) counts, per commit, whether `DataGrid` rendered,
// how many `HeaderCell`s rendered and the grid's own `actualDuration` (the
// Profiler's timer; the dev build keeps it). A fiber rendered in a commit when
// it is not the object the previous commit left in the tree and it performed
// work (React reuses the very same fiber for a subtree it skipped, and clears
// `PerformedWork` on one it cloned and bailed out of).
//
// Before KAN-1158 a shown column's heading measurement (React state on the
// grid) and the pinned «Nr.» column's rendered width each committed the whole
// grid again, and every header re-rendered on each commit. Now a toggle makes
// one grid commit, and only the shown column's header renders.

interface ToggleProfile {
  gridCommits: number
  headerCellRenders: number
  gridMs: number
}

declare global {
  interface Window {
    __gridProfile: { gridCommits: number; headerCellRenders: number; gridMs: number }
  }
}

function installProfiler() {
  const PERFORMED_WORK = 1
  type Fiber = {
    type: unknown
    flags: number
    child: Fiber | null
    sibling: Fiber | null
    actualDuration?: number
  }
  const profile = { gridCommits: 0, headerCellRenders: 0, gridMs: 0 }
  window.__gridProfile = profile
  const name = (type: unknown): string | undefined => {
    if (typeof type === 'function') return (type as { name?: string }).name
    if (type && typeof type === 'object') return name((type as { type?: unknown }).type)
    return undefined
  }
  const previousTree = new WeakMap<object, WeakSet<Fiber>>()
  const renderers = new Map<number, unknown>()
  ;(window as unknown as Record<string, unknown>).__REACT_DEVTOOLS_GLOBAL_HOOK__ = {
    renderers,
    supportsFiber: true,
    isDisabled: false,
    inject(renderer: unknown) {
      renderers.set(renderers.size + 1, renderer)
      return renderers.size
    },
    onCommitFiberRoot(_id: number, root: { current: Fiber }) {
      const previous = previousTree.get(root)
      const tree = new WeakSet<Fiber>()
      let gridRendered = false
      const stack: Fiber[] = [root.current]
      while (stack.length) {
        const fiber = stack.pop() as Fiber
        tree.add(fiber)
        if (fiber.child) stack.push(fiber.child)
        if (fiber.sibling) stack.push(fiber.sibling)
        const rendered = !previous?.has(fiber) && (fiber.flags & PERFORMED_WORK) === PERFORMED_WORK
        if (!rendered) continue
        const fiberName = name(fiber.type)
        if (fiberName === 'DataGrid') {
          gridRendered = true
          profile.gridMs += fiber.actualDuration ?? 0
        } else if (fiberName === 'HeaderCell') {
          profile.headerCellRenders += 1
        }
      }
      previousTree.set(root, tree)
      if (gridRendered) profile.gridCommits += 1
    },
    onCommitFiberUnmount() {},
    onPostCommitFiberRoot() {},
    onScheduleFiberRoot() {},
    checkDCE() {},
    setStrictMode() {},
  }
}

const ROWS = Array.from({ length: 50 }, (_, i) =>
  contact({
    id: `c${i}`,
    contactNumber: `K-${1001 + i}`,
    firstName: `Vorname${i}`,
    lastName: `Nachname${i}`,
    phoneMobile: `+41 79 000 ${String(i).padStart(2, '0')} 00`,
    email: `kunde${i}@example.ch`,
  }),
)

async function openContacts(page: Page) {
  await page.addInitScript(installProfiler)
  await serveStaffSession(page)
  // Registered after the session's: answered first.
  await page.route(/\/v1\/contacts\?/, (route) => route.fulfill({ json: contactPage(ROWS) }))
  await page.goto('/contacts')
  await expect(page.getByRole('cell', { name: 'K-1001', exact: true })).toBeVisible()
  // Start-up settles first: the texts that land after the first paint (main.tsx) re-render the
  // whole app once, toggle or not, and are no part of what a toggle costs.
  await page.waitForLoadState('networkidle')
  await page.getByRole('button', { name: 'Spalten' }).click()
  await page.waitForTimeout(500)
}

/** Toggles «Mobil» and returns what the grid did until the page settled. */
async function toggleMobile(page: Page, nowShown: boolean): Promise<ToggleProfile> {
  await page.evaluate(() => Object.assign(window.__gridProfile, { gridCommits: 0, headerCellRenders: 0, gridMs: 0 }))
  await page.getByRole('checkbox', { name: 'Mobil', exact: true }).click()
  const heading = page.getByRole('columnheader', { name: 'Mobil', exact: true })
  if (nowShown) await expect(heading).toBeVisible()
  else await expect(heading).toHaveCount(0)
  // Settle: a measurement in a layout effect, a ResizeObserver callback, the saved preference.
  await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))
  await page.waitForTimeout(300)
  return page.evaluate(() => ({ ...window.__gridProfile }))
}

test('a column toggle makes one grid commit, and renders only the shown column’s header', async ({ page }) => {
  await openContacts(page)
  const profiles: (ToggleProfile & { shown: boolean })[] = []
  for (let i = 0; i < 10; i++) {
    const shown = i % 2 === 0
    profiles.push({ shown, ...(await toggleMobile(page, shown)) })
  }
  const shown = profiles.filter((p) => p.shown)
  const hidden = profiles.filter((p) => !p.shown)
  const mean = (values: number[]) => Math.round((values.reduce((a, b) => a + b, 0) / values.length) * 10) / 10
  test.info().annotations.push({
    type: 'profile',
    description: JSON.stringify({
      commitsPerToggle: mean(profiles.map((p) => p.gridCommits)),
      headerRendersOnShow: mean(shown.map((p) => p.headerCellRenders)),
      headerRendersOnHide: mean(hidden.map((p) => p.headerCellRenders)),
      gridMsOnShow: mean(shown.map((p) => p.gridMs)),
      gridMsOnHide: mean(hidden.map((p) => p.gridMs)),
      profiles,
    }),
  })
  console.log('KAN-1158 profile', JSON.stringify(test.info().annotations.at(-1)?.description))
  for (const profile of profiles) expect(profile.gridCommits).toBe(1)
  for (const profile of shown) expect(profile.headerCellRenders).toBe(1)
  for (const profile of hidden) expect(profile.headerCellRenders).toBe(0)
})

// KAN-1158 moved the columns' minimums and the pinned offsets out of React state into CSS custom
// properties on the table, resolved only by a browser (jsdom keeps `var()` as text). Here, in
// Chromium, what KAN-578 and KAN-582 rule still holds: every heading is whole, in each language,
// with its body cells as wide as it is; and left-pinned columns stand one after the other.

/** Every column shown (an empty order and nothing hidden), «Name» pinned beside «Nr.». */
const EVERY_COLUMN = { columnLayout: { order: [], hidden: [], widths: {}, pinnedLeft: ['name'] } }

async function openEveryColumn(page: Page, language: string) {
  await page.addInitScript((uiLanguage) => localStorage.setItem('dms.preferences.ui', JSON.stringify({ uiLanguage })), language)
  await serveStaffSession(page)
  await page.route(/\/v1\/contacts\?/, (route) => route.fulfill({ json: contactPage(ROWS) }))
  await page.route(/\/v1\/me\/preferences\/grid(:|%3A)mdm\.contacts\.list$/, (route) => route.fulfill({ json: { payload: EVERY_COLUMN } }))
  await page.goto('/contacts')
  // 48 columns of 25 rows take a dev build a while on a busy machine.
  await expect(page.getByRole('cell', { name: 'K-1001', exact: true })).toBeVisible({ timeout: 20_000 })
  await expect.poll(() => page.getByRole('columnheader').count()).toBeGreaterThan(40)
}

/** Each header's width, what its heading needs (KAN-578) and the width of its first body cell. */
async function columnWidths(page: Page) {
  return page.evaluate(() => {
    const headers = [...document.querySelectorAll<HTMLElement>('[role="columnheader"]')]
    const firstRow = document.querySelector<HTMLElement>('[role="rowgroup"] + [role="rowgroup"] [role="row"]')
    const cells = [...(firstRow?.querySelectorAll<HTMLElement>(':scope > [role="cell"]') ?? [])]
    return headers.map((header, i) => {
      const label = header.querySelector<HTMLElement>('[data-heading-label]')
      return {
        text: header.textContent,
        sized: header.style.flex.startsWith('0 0'),
        width: header.getBoundingClientRect().width,
        needs: label ? Math.ceil(label.scrollWidth + 28) : 0,
        cellWidth: cells[i]?.getBoundingClientRect().width,
      }
    })
  })
}

for (const language of ['de', 'fr', 'it', 'en']) {
  test(`every heading is whole, its body cells as wide as it (${language})`, async ({ page }) => {
    await openEveryColumn(page, language)
    const columns = await columnWidths(page)
    // Column 1, «Kontaktnr.», is the known exception the test below pins.
    const cut = columns.filter((c, i) => i !== 1 && !c.sized && c.width + 0.5 < c.needs)
    expect(cut).toEqual([])
    const misaligned = columns.filter((c) => c.cellWidth === undefined || Math.abs(c.cellWidth - c.width) > 0.5)
    expect(misaligned).toEqual([])
  })
}

// A defect older than KAN-1158 (as on main before it), filed beside it: the locked «Kontaktnr.»
// column is on screen before the grid schema makes it sortable, and its heading is measured
// again only when its label or sort changes — not when the sort indicator first appears. Its
// heading is cut by the indicator's 18 px less its slack (6 px in German). Expected to fail
// until that ticket is built; then this `test.fail` goes red and is made a plain test.
test.fail('the «Kontaktnr.» heading is whole too (de)', async ({ page }) => {
  await openEveryColumn(page, 'de')
  const [, contactNumber] = await columnWidths(page)
  expect(contactNumber.width + 0.5).toBeGreaterThanOrEqual(contactNumber.needs)
})

test('left-pinned columns stick one after the other, scrolled sideways', async ({ page }) => {
  await openEveryColumn(page, 'de')
  const scroll = page.locator('.dg-scroll')
  await scroll.evaluate((el) => el.scrollTo({ left: el.scrollWidth }))
  await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))
  const edges = await page.evaluate(() => {
    const scrollBox = document.querySelector<HTMLElement>('.dg-scroll')!
    const header = (i: number) => document.querySelectorAll<HTMLElement>('[role="columnheader"]')[i].getBoundingClientRect()
    const firstRow = document.querySelector<HTMLElement>('[role="rowgroup"] + [role="rowgroup"] [role="row"]')!
    const cell = (i: number) => firstRow.querySelectorAll<HTMLElement>(':scope > [role="cell"]')[i].getBoundingClientRect()
    const left = scrollBox.getBoundingClientRect().left + scrollBox.clientLeft
    return {
      scrolled: scrollBox.scrollLeft > 0,
      headers: [header(0).left - left, header(1).left - header(0).right, header(2).left - header(1).right],
      cells: [cell(0).left - left, cell(1).left - cell(0).right, cell(2).left - cell(1).right],
      names: [1, 2].map((i) => document.querySelectorAll<HTMLElement>('[role="columnheader"]')[i].textContent),
    }
  })
  expect(edges.scrolled).toBe(true)
  // Checkboxes at the left edge, then «Nr.», then «Name», each against the one before.
  for (const gap of [...edges.headers, ...edges.cells]) expect(Math.abs(gap)).toBeLessThan(0.5)
  expect(edges.names[1]).toContain('Name')
})
