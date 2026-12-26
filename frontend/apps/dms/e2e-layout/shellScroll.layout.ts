import { expect, type Page } from '@playwright/test'
import { test } from './fixtures'
import { openPendingContract } from './pendingContract'

// KAN-1376: «The shell never scrolls; only the content region does» (AppShell). A field's hint is a
// visually hidden, absolutely positioned text; without a positioned `<main>` it belonged to the
// document, made it higher than the window, and the wheel over the sidebar scrolled the whole shell
// away and left a white area below it.

test.use({ viewport: { width: 1440, height: 900 } })

const shell = (page: Page) =>
  page.evaluate(() => ({
    documentHeight: document.documentElement.scrollHeight,
    documentWidth: document.documentElement.scrollWidth,
    scrolled: window.scrollY,
    top: document.querySelector('header')!.getBoundingClientRect().top,
  }))
const STILL = { documentHeight: 900, documentWidth: 1440, scrolled: 0, top: 0 }

test('a page longer than the window, with hinted fields: only the content region scrolls', async ({ page }) => {
  await openPendingContract(page)
  await expect(page.getByTestId('deal-deposit')).toBeVisible()
  const room = await page.evaluate(() => {
    const main = document.querySelector('main')!
    return main.scrollHeight - main.clientHeight
  })
  expect(room, 'the proof needs a page longer than the window').toBeGreaterThan(200)
  expect(await shell(page)).toEqual(STILL)

  // The wheel over the sidebar, then over the content.
  await page.mouse.move(100, 450)
  await page.mouse.wheel(0, 2000)
  await page.mouse.move(900, 450)
  await page.mouse.wheel(0, 2000)
  await expect.poll(() => page.evaluate(() => document.querySelector('main')!.scrollTop)).toBeGreaterThan(200)
  expect(await shell(page)).toEqual(STILL)
})

test('the focus moving through the whole page with Tab leaves the shell in place', async ({ page }) => {
  await openPendingContract(page)
  await expect(page.getByTestId('deal-deposit')).toBeVisible()
  await page.locator('main a, main button').first().focus()
  for (let i = 0; i < 40; i += 1) {
    await page.keyboard.press('Tab')
    expect(await shell(page), `after ${i + 1} × Tab`).toEqual(STILL)
  }
})
