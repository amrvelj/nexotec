import { expect, type Locator, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-948, KAN-1169: «Bewertung erstellen» in a real browser. At a normal window its dialog shows whole
// values and whole labels, and the first page's identify row stands on one line. jsdom lays nothing out.

async function openCreate(page: Page) {
  await serveStaffSession(page, { writableCapabilities: ['valuations'] })
  await page.goto('/valuations/new')
  await expect(page.getByRole('button', { name: 'Identifizieren' })).toBeVisible()
}
const bottom = async (control: Locator) => {
  const box = (await control.boundingBox())!
  return box.y + box.height
}

test('«Fahrzeug identifizieren» and its button stand on one line', async ({ page }) => {
  await openCreate(page)
  const field = await bottom(page.getByRole('textbox', { name: /^Fahrzeug identifizieren/ }))
  expect(Math.abs(field - (await bottom(page.getByRole('button', { name: 'Identifizieren' }))))).toBeLessThan(1)
})
