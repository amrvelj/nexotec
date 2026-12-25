import { expect, type Locator, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-986 (KAN-910 criterion 4): the collapsible sidebar groups at 1440 × 768,
// laid out by a real browser. Both headings stay findable — inside the scroll
// area's visible rect and covered by nothing — and the current page's entry is
// scrolled into view when its group opens. A stuck heading sits flush with the
// scroll area's edge, so no entry shows through between them (padding on the
// scroll area did exactly that before KAN-910 PR-1's fix).

const HEADING = { administration: 'administration', nexotec: 'nexotec' } as const

function scrollArea(page: Page): Locator {
  return page.locator('[data-sidebar-scroll]')
}

function heading(page: Page, id: string): Locator {
  return page.locator(`[data-nav-group-heading="${id}"] button[aria-expanded]`)
}

function currentEntry(page: Page): Locator {
  return scrollArea(page).locator('[aria-current="page"]')
}

/** The element lies inside the scroll area's visible rect, and the browser
 * hits it — not something drawn over it — at its middle and near both ends. */
async function expectFindable(page: Page, element: Locator, name: string): Promise<void> {
  await expect(element, name).toBeVisible()
  await expect
    .poll(
      async () => {
        const area = await scrollArea(page).boundingBox()
        const box = await element.boundingBox()
        if (!area || !box) return `${name}: not laid out`
        if (box.y < area.y - 0.5 || box.y + box.height > area.y + area.height + 0.5) {
          return `${name}: outside the scroll area (${Math.round(box.y)}–${Math.round(box.y + box.height)} of ${Math.round(area.y)}–${Math.round(area.y + area.height)})`
        }
        const hit = await element.evaluate((el) => {
          const r = el.getBoundingClientRect()
          const x = r.left + r.width / 2
          return [r.top + 2, r.top + r.height / 2, r.bottom - 2].every((y) => {
            const top = document.elementFromPoint(x, y)
            return top !== null && el.contains(top)
          })
        })
        return hit ? 'findable' : `${name}: covered`
      },
      { message: name },
    )
    .toBe('findable')
}

/** A heading stuck at an edge of the scroll area sits flush with it: the
 * point just inside that edge is the heading's own (or the bare scroll area),
 * never the list scrolled behind it. */
async function expectStuckHeadingsFlush(page: Page): Promise<void> {
  const result = await page.evaluate(() => {
    const scroller = document.querySelector('[data-sidebar-scroll]')!
    const area = scroller.getBoundingClientRect()
    const problems: string[] = []
    for (const wrapper of document.querySelectorAll<HTMLElement>('[data-nav-group-heading]')) {
      const r = wrapper.getBoundingClientRect()
      const x = r.left + r.width / 2
      for (const [edge, gap] of [
        ['top', r.top - area.top],
        ['bottom', area.bottom - r.bottom],
      ] as const) {
        // Stuck at this edge: within a few pixels of it, but not exactly in the flow's place.
        if (gap < 0 || gap > 24) continue
        // Every pixel row between the edge and the heading: the scroll area's own
        // background and its empty spacer blocks (`aria-hidden`, the breathing
        // room at either end) are fine; anything else inside it shows through.
        const rows = Array.from({ length: Math.max(1, Math.floor(gap)) }, (_, i) =>
          edge === 'top' ? area.top + 0.5 + i : area.bottom - 0.5 - i,
        )
        const shows = rows.some((y) => {
          const hit = document.elementFromPoint(x, y)
          return (
            hit !== null &&
            hit !== scroller &&
            scroller.contains(hit) &&
            !wrapper.contains(hit) &&
            hit.getAttribute('aria-hidden') !== 'true'
          )
        })
        if (shows) {
          problems.push(`${wrapper.dataset.navGroupHeading} at the ${edge}: the list shows through a ${Math.round(gap)} px gap`)
        }
      }
    }
    return problems
  })
  expect(result).toEqual([])
}

test.beforeEach(async ({ page }) => {
  await serveStaffSession(page)
})

test('on arrival in Verwaltung: both headings and the current entry are findable', async ({ page }) => {
  // «Nummernkreise» is far enough down Verwaltung's entries that the group must
  // scroll to show it above the Nexotec heading stuck at the foot (the menus
  // of KAN-910 PR-2 stand at the top of the group).
  await page.goto('/administration/number-ranges')
  await expect(heading(page, HEADING.administration)).toHaveAttribute('aria-expanded', 'true')
  await expect(heading(page, HEADING.nexotec)).toHaveAttribute('aria-expanded', 'false')

  await expectFindable(page, heading(page, HEADING.administration), 'Verwaltung heading')
  await expectFindable(page, heading(page, HEADING.nexotec), 'Nexotec heading')
  await expectFindable(page, currentEntry(page), 'current entry «Nummernkreise»')
  await expectStuckHeadingsFlush(page)
})

test('both groups open: both headings and the opened group are findable', async ({ page }) => {
  await page.goto('/administration/number-ranges')
  await expect(heading(page, HEADING.administration)).toHaveAttribute('aria-expanded', 'true')
  // Opening Nexotec by hand scrolls its entries into view (Verwaltung's
  // heading then sticks at the top); its first entry is findable.
  await heading(page, HEADING.nexotec).click()
  await expect(heading(page, HEADING.nexotec)).toHaveAttribute('aria-expanded', 'true')

  await expectFindable(page, heading(page, HEADING.administration), 'Verwaltung heading')
  await expectFindable(page, heading(page, HEADING.nexotec), 'Nexotec heading')
  await expectFindable(page, page.locator('#nav-group-nexotec a').first(), 'Nexotec\'s first entry')
  await expectStuckHeadingsFlush(page)
})

test('both groups closed: both headings are findable', async ({ page }) => {
  await page.goto('/administration/number-ranges')
  await heading(page, HEADING.administration).click()
  await expect(heading(page, HEADING.administration)).toHaveAttribute('aria-expanded', 'false')
  await expect(heading(page, HEADING.nexotec)).toHaveAttribute('aria-expanded', 'false')
  // The user scrolls back to the top: the module entries fill the area, and
  // both headings stay findable at its foot.
  await scrollArea(page).evaluate((el) => el.scrollTo({ top: 0 }))
  expect(await scrollArea(page).evaluate((el) => el.scrollHeight > el.clientHeight), 'the list overflows at 768 px').toBe(true)

  await expectFindable(page, heading(page, HEADING.administration), 'Verwaltung heading')
  await expectFindable(page, heading(page, HEADING.nexotec), 'Nexotec heading')
  await expectStuckHeadingsFlush(page)
})

test('inside Nexotec: both headings and its current entry are findable', async ({ page }) => {
  // Nexotec's last entry: the group opens on arrival and scrolls as far as it.
  await page.goto('/platform/status')
  await expect(heading(page, HEADING.nexotec)).toHaveAttribute('aria-expanded', 'true')
  await expect(heading(page, HEADING.administration)).toHaveAttribute('aria-expanded', 'false')

  await expectFindable(page, heading(page, HEADING.administration), 'Verwaltung heading')
  await expectFindable(page, heading(page, HEADING.nexotec), 'Nexotec heading')
  await expectFindable(page, currentEntry(page), 'current entry «Status»')
  await expectStuckHeadingsFlush(page)
})
