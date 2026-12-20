// KAN-1255 (nightly staging test, 2026-12-20): the drives' screenshots showed native date and time
// fields as «12/20/2026» and «01:50 AM» on German screens. Proven here in the drives' own browser
// (playwright.drives.config.ts, `launchOptions`): such a field is drawn as a Swiss German browser
// draws it - day, month, year, and a 24-hour time without AM/PM - in the desk's window and in the
// phone's. The page is answered inside the browser on the target's own origin, as in
// guard.harness.ts: nothing reaches staging, no sign-in.

import type { Page } from '@playwright/test'
import { expect, nativeFieldParts, test } from '../support/drive'

async function openFields(page: Page): Promise<void> {
  await page.route('**/__drive-native-fields/**', (route) =>
    route.fulfill({
      contentType: 'text/html',
      body: `<label>Datum Beginn <input type="date" value="2026-12-20"></label>
        <label>Beginn <input type="time" value="01:50"></label>`,
    }),
  )
  await page.goto('/__drive-native-fields/dialog')
}

test('Ein Datumsfeld zeigt Tag, Monat, Jahr und ein Zeitfeld 24 Stunden, wie ein Schweizer Browser', async ({ page }) => {
  await openFields(page)
  expect(await nativeFieldParts(page, 'Datum Beginn')).toEqual([20, 12, 2026])
  expect(await nativeFieldParts(page, 'Beginn')).toEqual([1, 50])
})

test('Am Telefon ebenso', async ({ phone }) => {
  await openFields(phone)
  expect(await nativeFieldParts(phone, 'Datum Beginn')).toEqual([20, 12, 2026])
  expect(await nativeFieldParts(phone, 'Beginn')).toEqual([1, 50])
})
