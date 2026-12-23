import { expect, type Page } from '@playwright/test'

import { contact, contactPage } from '../src/test/fixtures'
import { serveStaffSession, test } from './fixtures'

// KAN-1297 (KAN-1204 follow-up): a column's resize strip (`.dg-resize-handle`, 6px at its
// heading's right edge) sat at `z-index: 4`, inside the header row's stacking context, while a
// left-pinned heading stands at PINNED_HEADING_Z (3). A heading that scrolls under a pinned one
// forms no stacking context of its own, so its strip drew over the pinned heading and took its
// pointer there: a click meant to sort the pinned column started a resize of another. In
// Chromium, here: at every horizontal scroll, whatever the pointer meets across a pinned heading
// belongs to that pinned heading; and the pinned columns' own strips still take a drag.

const ROWS = Array.from({ length: 20 }, (_, i) =>
  contact({ id: `c${i}`, contactNumber: `K-${1001 + i}`, firstName: `Vorname${i}`, lastName: `Nachname${i}` }),
)

/** Every column shown, «Name» pinned beside «Nr.»: a wide grid that scrolls under two pinned headings. */
const EVERY_COLUMN = { columnLayout: { order: [], hidden: [], widths: {}, pinnedLeft: ['name'] } }

async function openContacts(page: Page) {
  await serveStaffSession(page)
  await page.route(/\/v1\/contacts\?/, (route) => route.fulfill({ json: contactPage(ROWS) }))
  await page.route(/\/v1\/me\/preferences\/grid(:|%3A)mdm\.contacts\.list$/, (route) => route.fulfill({ json: { payload: EVERY_COLUMN } }))
  await page.goto('/contacts')
  await expect(page.getByRole('cell', { name: 'K-1001', exact: true })).toBeVisible({ timeout: 20_000 })
  await expect.poll(() => page.getByRole('columnheader').count()).toBeGreaterThan(40)
}

/** At each scroll step, every point across each left-pinned heading: who the pointer meets there. */
async function strayHitsOverPinnedHeadings(page: Page) {
  return page.evaluate(async () => {
    const headings = () => [...document.querySelectorAll<HTMLElement>('[role="columnheader"]')]
    const pinned = () => headings().filter((h) => getComputedStyle(h).position === 'sticky')
    let scroller: HTMLElement | null = pinned()[0] ?? null
    while (scroller && !(scroller.scrollWidth > scroller.clientWidth && /(auto|scroll)/.test(getComputedStyle(scroller).overflowX))) {
      scroller = scroller.parentElement
    }
    if (!scroller) return { error: 'no horizontal scroll area', stray: [], steps: 0, pinned: 0 }
    const stray: string[] = []
    let steps = 0
    // Several columns' right edges pass under the pinned headings in the first 900 px; a step of
    // 3 px is half the strip's width, so no strip slips between two steps.
    const end = Math.min(scroller.scrollWidth - scroller.clientWidth, 900)
    for (let left = 0; left <= end; left += 3) {
      scroller.scrollLeft = left
      await new Promise((resolve) => requestAnimationFrame(resolve))
      steps += 1
      for (const heading of pinned()) {
        const box = heading.getBoundingClientRect()
        // Inside the heading, short of its own right edge, where its own strip lies.
        for (let x = Math.ceil(box.left) + 1; x < box.right - 4; x += 1) {
          const hit = document.elementFromPoint(x, box.top + box.height / 2)
          if (!hit || !heading.contains(hit)) {
            const owner = hit?.closest<HTMLElement>('[role="columnheader"]')
            stray.push(`${heading.textContent?.trim()} at x=${x}, scroll ${left}: ${hit?.className || hit?.tagName} of «${owner?.textContent?.trim()}»`)
          }
        }
      }
    }
    return { error: null, stray, steps, pinned: pinned().length }
  })
}

test('a resize strip never covers a pinned heading, at any horizontal scroll', async ({ page }) => {
  await openContacts(page)
  await expect(page.locator('.dg-resize-handle').first()).toBeAttached()
  const result = await strayHitsOverPinnedHeadings(page)
  expect(result.error).toBeNull()
  expect(result.pinned).toBeGreaterThanOrEqual(2)
  expect(result.steps).toBeGreaterThan(10)
  expect(result.stray.slice(0, 5)).toEqual([])
})

/** What the pointer meets 1px inside a heading's right edge: its resize strip, if it takes it. */
async function atRightEdge(page: Page, name: RegExp): Promise<string> {
  const box = await page.getByRole('columnheader', { name }).boundingBox()
  if (!box) throw new Error(`no heading ${name}`)
  return page.evaluate(
    ({ x, y }) => (document.elementFromPoint(x, y) as HTMLElement | null)?.className ?? '',
    { x: box.x + box.width - 1, y: box.y + box.height / 2 },
  )
}

test('a pinned column’s own resize strip, and a scrolling one’s, still take the pointer', async ({ page }) => {
  await openContacts(page)
  expect(await atRightEdge(page, /^Name/)).toContain('dg-resize-handle')
  // KAN-1206: «Rollen», a default column (an automatic one, «Typ», is left out where the width does not allow it).
  expect(await atRightEdge(page, /^Rollen/)).toContain('dg-resize-handle')
})
