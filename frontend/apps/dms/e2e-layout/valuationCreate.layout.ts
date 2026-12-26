import { expect, type Locator, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-948, KAN-1169: «Bewertung erstellen» in a real browser. At a normal window its dialog shows whole
// values and whole labels, and the first page's identify row stands on one line. jsdom lays nothing out.

const BY_HAND = {
  de: 'Ohne Konfigurator von Hand erfassen',
  fr: 'Saisir à la main sans configurateur',
  it: 'Rileva a mano senza configuratore',
  en: 'Enter by hand instead',
}

async function openCreate(page: Page, language = 'de') {
  await serveStaffSession(page, { writableCapabilities: ['valuations'] })
  await page.route('**/v1/me/preferences/ui', (route) => route.fulfill({ json: { payload: { uiLanguage: language } } }))
  await page.goto('/valuations/new')
  await expect(page.locator('html')).toHaveAttribute('lang', new RegExp(`^${language}`))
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

/** What does not show whole: a value or placeholder wider than its box, a word of a label broken in two. */
const cut = (page: Page) =>
  page.getByRole('dialog').evaluate((dialog) => {
    const out: string[] = []
    for (const input of Array.from(dialog.querySelectorAll('input'))) {
      const name = input.labels?.[0]?.textContent ?? input.placeholder
      const measure = document.createElement('canvas').getContext('2d')!
      const style = getComputedStyle(input)
      measure.font = style.font
      const room = input.offsetWidth - ['paddingLeft', 'paddingRight', 'borderLeftWidth', 'borderRightWidth'].reduce((sum, side) => sum + parseFloat(style[side as 'paddingLeft']), 0)
      for (const text of [input.value, input.placeholder]) if (measure.measureText(text).width > room) out.push(`${name}: ${text} (${Math.ceil(measure.measureText(text).width)} in ${room})`)
    }
    for (const label of Array.from(dialog.querySelectorAll('label'))) {
      label.style.wordBreak = 'normal'
      if (label.getBoundingClientRect().width > label.parentElement!.getBoundingClientRect().width + 1) out.push(`label ${label.textContent}`)
      label.style.wordBreak = ''
    }
    return out
  })
/** How far the fields of one row stand apart in height. */
const unevenness = async (fields: Locator[]) => {
  const tops = await Promise.all(fields.map(async (field) => (await field.boundingBox())!.y))
  return Math.max(...tops) - Math.min(...tops)
}

for (const [language, byHand] of Object.entries(BY_HAND)) {
  test(`the dialog shows whole values and labels, each row on one line (${language})`, async ({ page }) => {
    await openCreate(page, language)
    await page.getByRole('button', { name: byHand }).click()
    const field = (i: number) => page.getByRole('dialog').locator('input').nth(i)
    await expect(field(0)).toBeVisible()
    // VIN, first registration, mileage · make, model, trim · plate · Rohwert, days.
    expect(await cut(page)).toEqual([])
    const rows = [[0, 1, 2], [3, 4, 5], [7, 8]]
    for (const row of rows) expect(await unevenness(row.map(field))).toBeLessThan(1)
    // The widest figures a car has: a VIN of wide letters, seven digits, six.
    await field(0).fill('WMWMW1KZAW1331000')
    await field(1).fill('31.12.2025')
    await field(2).fill('1250000')
    await field(7).fill('412000')
    await page.keyboard.press('Tab')
    expect(await cut(page)).toEqual([])
    for (const row of rows) expect(await unevenness(row.map(field))).toBeLessThan(1)
    if (process.env.KAN948_SHOTS) await page.screenshot({ path: `${process.env.KAN948_SHOTS}/kan948-create-${language}.png` })
  })
}
