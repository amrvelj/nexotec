import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1293: the kit's process bar is sticky at the bottom of the shell's scroll area, and that
// area (`<main>`) has bottom padding. A sticky element stops at the padding's inner edge, so
// while a long process scrolled, the page's content showed in a strip beneath the bar. Here, in a
// real browser (jsdom lays nothing out): scrolled to the middle of a long process, the bar is
// flush with the window's bottom, on a wide and a narrow window; and on a short page the bar still sits at the bottom, where it sat before.

async function openOnboarding(page: Page): Promise<void> {
  await serveStaffSession(page)
  await page.goto('/platform/dealerships/onboarding')
  await expect(page.locator('[data-process-bar]')).toBeVisible()
}

/** Where the bar's lower edge is against the window's (the scroll area's) lower edge, and what
 * the browser paints just under the bar's middle: nothing of the page may be found there. */
async function underTheBar(page: Page): Promise<{ gap: number; beneath: string[] }> {
  return page.evaluate(() => {
    const bar = document.querySelector('[data-process-bar]') as HTMLElement
    const main = document.querySelector('main') as HTMLElement
    const barBox = bar.getBoundingClientRect()
    const windowBottom = main.getBoundingClientRect().bottom
    const beneath: string[] = []
    for (let y = Math.ceil(barBox.bottom) + 1; y < windowBottom - 1; y += 4) {
      const top = document.elementFromPoint((barBox.left + barBox.right) / 2, y)
      if (top && top !== main) beneath.push(`${top.tagName} at y=${y}`)
    }
    return { gap: windowBottom - barBox.bottom, beneath }
  })
}

for (const [name, viewport] of [
  ['wide', { width: 1280, height: 340 }],
  ['narrow', { width: 420, height: 600 }],
] as const) {
  test(`no content shows beneath the process bar while a long process scrolls (${name} window)`, async ({ page }) => {
    await page.setViewportSize(viewport)
    await openOnboarding(page)
    const scrollable = await page.evaluate(() => {
      const main = document.querySelector('main') as HTMLElement
      const room = main.scrollHeight - main.clientHeight
      main.scrollTop = Math.round(room / 2)
      return room
    })
    // The proof needs a process longer than the window: content must be there to show through.
    expect(scrollable, 'the process must be longer than the window').toBeGreaterThan(120)

    const under = await underTheBar(page)
    expect(under.beneath, 'content shows beneath the bar').toEqual([])
    expect(Math.abs(under.gap), "the bar is flush with the window's bottom").toBeLessThan(1)
    if (process.env.KAN1293_SCREENSHOT_DIR) {
      await page.screenshot({ path: `${process.env.KAN1293_SCREENSHOT_DIR}/kan1293-process-bar-${viewport.width}.png` })
    }
  })
}

test('on a short page the bar still sits at the bottom of its page, held there by the free height above it', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 1400 })
  await openOnboarding(page)
  const box = await page.evaluate(() => {
    const main = document.querySelector('main') as HTMLElement
    const barElement = document.querySelector('[data-process-bar]') as HTMLElement
    const bar = barElement.getBoundingClientRect()
    const column = barElement.parentElement as HTMLElement
    const before = barElement.previousElementSibling as HTMLElement
    return {
      scrolls: main.scrollHeight > main.clientHeight,
      // The bar ends where its column ends: the lower sticky edge moved nothing.
      barToColumnEnd: column.getBoundingClientRect().bottom - bar.bottom,
      freeHeightAbove: bar.top - before.getBoundingClientRect().bottom,
      // Under the column, the shell's free strip is still there.
      stripUnderColumn: main.getBoundingClientRect().bottom - column.getBoundingClientRect().bottom,
    }
  })
  expect(box.scrolls).toBe(false)
  expect(Math.abs(box.barToColumnEnd)).toBeLessThan(1)
  expect(box.freeHeightAbove).toBeGreaterThan(200)
  expect(box.stripUnderColumn).toBeGreaterThanOrEqual(60)
})
