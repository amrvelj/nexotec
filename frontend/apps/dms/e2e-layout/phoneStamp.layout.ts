import { expect } from '@playwright/test'
import { aDay, NO_MAY, personDays, presence } from '../src/modules/worktime/test/dayFixtures'
import { serveStaffSession, test } from './fixtures'

// KAN-1876 (Z.12, Z.13): on the phone «Kommen» and «Gehen» are in sight without scrolling, a thumb's size, and nothing
// of the stamp or of «Heute» is cut or leaves the smallest phone's window, in any language.

const DAY = '2027-01-11'
const CAME = presence(DAY, '07:28', null, { may: { ...NO_MAY, correct: true } })

for (const language of ['de', 'fr', 'it', 'en'] as const) {
  for (const [path, state] of [['/workshop', 'come'], ['/my-time', 'go']] as const) {
    test(`${path} has the stamp on top at 360 px in ${language}`, async ({ page }) => {
      await page.clock.setFixedTime(new Date('2027-01-11T10:14:00Z'))
      await page.setViewportSize({ width: 360, height: 640 })
      const open = state === 'go' ? { id: CAME.id, startedAt: CAME.startedAt } : null
      await serveStaffSession(page, { writableCapabilities: ['own_time', 'workshop_clock'], stamp: { stamps: true, open } })
      await page.route('**/v1/me/preferences/ui', (route) => route.fulfill({ json: { payload: { uiLanguage: language } } }))
      await page.route('**/worktime/people/*/days?*', (route) =>
        route.fulfill({ json: personDays([aDay(DAY, open ? { actualMinutes: 206, presences: [CAME], may: { add: true, addNeedsReason: false } } : {})]) }),
      )
      await page.goto(path)
      await expect(page.locator('html')).toHaveAttribute('lang', new RegExp(`^${language}`))
      const button = page.locator('[data-stamp] button')
      await expect(button).toBeInViewport({ ratio: 1 })
      const card = page.locator('main section').first()
      await expect(card).toContainText('07:30')
      expect((await button.boundingBox())!.height).toBeGreaterThanOrEqual(56)
      for (const action of await card.getByRole('button').all()) expect((await action.boundingBox())!.height).toBeGreaterThanOrEqual(44)
      const cut = await page.evaluate(() => ({
        page: document.documentElement.scrollWidth,
        texts: [...document.querySelectorAll('[data-stamp] *, main section *')]
          .filter((element) => element.scrollWidth > element.clientWidth + 1 && element.clientWidth > 1)
          .map((element) => element.textContent),
      }))
      expect(cut).toEqual({ page: 360, texts: [] })
    })
  }
}
