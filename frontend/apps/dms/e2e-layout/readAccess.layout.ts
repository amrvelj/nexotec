import { expect, type Page } from '@playwright/test'
import type { ReadAccessCellRead } from '../src/api/types'
import { serveStaffSession, test } from './fixtures'

// KAN-872: on «Leserechte» the setting is the whole point of a cell, and «mit» and «ohne Preise» differ
// at its end — which the field cut off. The notes above the table lost their line ends in the box.

const ROLES = ['sales', 'aftersales', 'parts', 'inventory', 'finance', 'technician', 'auditor'] as const
const MODULES = ['stock', 'sales', 'valuations', 'workshop', 'contacts', 'vehicles'] as const

/** Every setting the page knows, spread over the cells; the longest, «ohne Preise», in each column. */
const CELLS: ReadAccessCellRead[] = ROLES.flatMap((role) =>
  MODULES.map((module) => {
    const alwaysReadable = module === 'contacts' || module === 'vehicles'
    const isPartial = module === 'workshop' && (role === 'parts' || role === 'auditor')
    const mayRead = alwaysReadable || isPartial || role !== 'technician'
    const withPrices = mayRead && role !== 'inventory'
    return { role, module, mayRead, withPrices, isDefault: role !== 'inventory', isPartial, alwaysReadable, isFixed: role === 'finance', withoutPricesAvailable: !alwaysReadable }
  }),
)

async function openReadAccess(page: Page, language: string) {
  await serveStaffSession(page, { writableCapabilities: ['dealership_users'] })
  await page.route('**/v1/me/preferences/ui', (route) => route.fulfill({ json: { payload: { uiLanguage: language } } }))
  await page.route('**/v1/dealerships/*/read-access', (route) => route.fulfill({ json: { items: CELLS } }))
  await page.goto('/administration/business/read-access')
  await expect(page.locator('html')).toHaveAttribute('lang', new RegExp(`^${language}`))
  await expect(page.getByRole('table').getByRole('textbox')).toHaveCount(24)
  await page.evaluate(() => document.fonts.ready)
}

for (const language of ['de', 'fr', 'it', 'en'] as const) {
  test(`every setting and every note can be read in full in ${language}`, async ({ page }) => {
    await openReadAccess(page, language)
    for (const width of [1024, 1280, 1440]) {
      await page.setViewportSize({ width, height: 900 })
      await page.waitForTimeout(400)
      const cut = await page.getByRole('table').getByRole('textbox').evaluateAll((fields) =>
        (fields as HTMLInputElement[]).filter((field) => field.scrollWidth > field.clientWidth).map((field) => field.value),
      )
      expect(cut, `settings cut at ${width} px`).toEqual([])
      const overrun = await page.getByRole('main').getByRole('listitem').evaluateAll((notes) =>
        notes.map((note) => {
          const text = document.createRange()
          text.selectNodeContents(note)
          return Math.max(0, Math.round(text.getBoundingClientRect().right - note.getBoundingClientRect().right))
        }),
      )
      expect(overrun, `px a note runs out of the box at ${width} px`).toEqual([0, 0, 0, 0])
    }
  })
}

// A browser takes the focus off a button that is disabled or removed; the setting's field keeps it.
test('«Auf Standard» by keyboard leaves the focus in the cell', async ({ page }) => {
  await openReadAccess(page, 'de')
  await page.route('**/v1/dealerships/*/read-access/inventory/stock', (route) =>
    route.fulfill({ json: { ...CELLS.find((cell) => cell.role === 'inventory' && cell.module === 'stock')!, withPrices: true, isDefault: true } }),
  )
  await page.getByRole('button', { name: 'Auf Standard zurücksetzen: Lager, Lager' }).focus()
  await page.keyboard.press('Enter')
  const field = page.getByRole('textbox', { name: 'Lager, Lager' })
  await expect(field).toHaveValue('darf lesen, mit Preisen')
  await expect(field).toBeFocused()
})
