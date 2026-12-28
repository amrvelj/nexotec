import { expect } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1784: «Mein Tag» of the workshop (`/workshop`, WorkshopMyDayPage) read `day.data.jobs.length`, and the
// fixtures' generic answer has no `jobs`, so the page threw and no layout test could open it. The fixtures now
// answer the technician's day as the server does (`MyDayRead`: `jobs` always, `runningClock` or null).
// A phone is where a technician reads it (P1): the page stays inside the window there and at a desk.

for (const viewport of [
  { width: 390, height: 844 },
  { width: 1440, height: 900 },
]) {
  test(`«Mein Tag» opens with nothing planned and stays inside the window at ${viewport.width} px`, async ({ page }) => {
    await page.setViewportSize(viewport)
    await serveStaffSession(page)
    await page.goto('/workshop')
    await expect(page.getByText('Heute ist für Sie nichts geplant. Suchen Sie oben ein Fahrzeug im Haus.')).toBeVisible()
    const width = await page.evaluate(() => document.documentElement.scrollWidth)
    expect(width).toBeLessThanOrEqual(viewport.width)
  })
}
