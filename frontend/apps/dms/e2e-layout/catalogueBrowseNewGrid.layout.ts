import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1207 (UIR-04): Katalog › Durchsuchen on the toolbar line in a real browser — «Alle Varianten» counted over the
// drill-down's scope, the search, «Filter», «Ansicht» and refresh on one line under the drill-down; no views control.
// `KAN1207_SHOTS=<dir>` also writes the ticket's screenshots. The grid's schema is the fixtures' (`…/grid-schema`).

const variant = (id: string, variantName: string, ps: number, fuelType: string, transmission: string) => ({
  id, brandId: 'b1', brandDisplayName: 'Volkswagen', modelGroupId: 'g1', modelGroupName: 'Golf', variantName,
  modelYearFrom: 2020, modelYearTo: null, inProduction: true, vehicleKind: 'passenger_car', fuelType, bodyStyle: 'hatchback',
  drivetrain: 'fwd', transmission, typeApprovalNumbers: ['1VB123'], currentPrice: null,
  spec: { ps, kw: Math.round(ps * 0.7355), displacementCcm: 1984, doors: 5, seats: 5, trimName: null },
  updatedAt: '2026-01-01T00:00:00Z',
})
const ROWS = [
  variant('v1', 'Golf 2.0 TSI GTI DSG', 245, 'petrol', 'automatic'),
  variant('v2', 'Golf 1.5 eTSI Life DSG', 150, 'petrol', 'automatic'),
  variant('v3', 'Golf 2.0 TDI Style', 150, 'diesel', 'manual'),
  variant('v4', 'Golf 1.4 eHybrid', 204, 'hybrid_plug_in', 'automatic'),
]

// The reference lists the grid labels its codes from (one batched read, KAN-940), in German.
const LABELS: Record<string, Record<string, string>> = {
  vehicle_kind: { passenger_car: 'Personenwagen' },
  fuel_type: { petrol: 'Benzin', diesel: 'Diesel', hybrid_plug_in: 'Plug-in-Hybrid' },
  body_style: { hatchback: 'Schrägheck' },
  drivetrain: { fwd: 'Frontantrieb' },
  transmission: { automatic: 'Automat', manual: 'Schaltgetriebe' },
}
const value = (listCode: string, valueCode: string, label: string) => ({
  id: `${listCode}-${valueCode}`, listCode, valueCode, labelDe: label, labelFr: label, labelIt: label, labelEn: label, sortOrder: 0, active: true,
})

async function serve(page: Page) {
  await serveStaffSession(page)
  await page.route('**/v1/reference-data?**', (route) => {
    const codes = (new URL(route.request().url()).searchParams.get('listCodes') ?? '').split(',').filter(Boolean)
    const lists = codes.map((listCode) => ({ listCode, items: Object.entries(LABELS[listCode] ?? {}).map(([code, label]) => value(listCode, code, label)) }))
    return route.fulfill({ json: { lists, unknownListCodes: [] } })
  })
  // Registered after the session's: answered first.
  await page.route('**/v1/catalogue/brands?**', (route) => route.fulfill({ json: { items: [{ name: 'Volkswagen', brandNr: '2', models: ['Golf'] }], state: 'ok' } }))
  await page.route('**/v1/catalogue/model-groups?**', (route) =>
    route.fulfill({ json: { items: [{ key: '104', name: 'Golf (2019-)', model: 'Golf', modelSearch: 'GOLF', productionYearFrom: 2019, productionYearTo: null }], state: 'ok' } }),
  )
  await page.route('**/v1/catalogue/facets?**', (route) =>
    route.fulfill({ json: { browseAvailable: true, state: 'ok', coded: { transmission: [{ valueCode: 'automatic' }, { valueCode: 'manual' }] }, numeric: {} } }),
  )
  // The scope holds 86 versions; a narrowed page (a filter) holds the rows that pass «PS mindestens 200».
  await page.route('**/v1/catalogue/variants?**', (route) => {
    const narrowed = new URL(route.request().url()).searchParams.has('filter')
    const items = narrowed ? ROWS.filter((r) => r.spec.ps >= 200) : ROWS
    return route.fulfill({ json: { items, nextCursor: null, total: narrowed ? items.length : 86, totalIsEstimate: false, browseAvailable: true, state: 'ok' } })
  })
}

async function shot(page: Page, name: string) {
  await page.locator('[data-grid-toolbar] input').first().blur()
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/${name}.png` })
}

for (const width of [1440, 1600]) {
  test(`/catalogue at ${width} px: «Alle Varianten» with the scope's count, the search, «Filter» and «Ansicht» on one line`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await serve(page)
    await page.goto('/catalogue?brand=Volkswagen')
    await expect(page.getByText('Golf 2.0 TSI GTI DSG')).toBeVisible()
    await expect(page.getByRole('button', { name: /^Alle Varianten, 86\b/ })).toBeVisible()
    await expect(page.locator('[data-views-trigger-label]')).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Filter', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Ansicht', exact: true })).toBeVisible()
    const tab = (await page.locator('[data-view-tab="all"]').boundingBox())!
    const search = (await page.locator('[data-grid-toolbar] input').first().boundingBox())!
    expect(search.y).toBeLessThan(tab.y + tab.height)
    await shot(page, `kan1207-catalogue-${width}`)
  })
}

test('/catalogue: a link\'s «PS mindestens 200»; «Alle Varianten» without a count until the whole scope was read', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serve(page)
  const filters = JSON.stringify([{ id: 'p', fieldId: 'ps', type: 'number', condition: 'atLeast', value: 200 }])
  await page.goto(`/catalogue?brand=Volkswagen&filters=${encodeURIComponent(filters)}`)
  await expect(page.getByText('Golf 1.4 eHybrid')).toBeVisible()
  await expect(page.getByText('Golf 2.0 TDI Style')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Alle Varianten', exact: true })).toBeVisible()
  await shot(page, 'kan1207-catalogue-filtered-1600')
})

// The search placeholder is whole on the line in every UI language at 1440 px (§ i18n: no ellipsis on a label).
for (const language of ['de', 'fr', 'it', 'en'] as const) {
  test(`/catalogue: the search placeholder is whole in ${language} at 1440 px`, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await serve(page)
    await page.route('**/v1/me/preferences/ui', (route) => route.fulfill({ json: { payload: { uiLanguage: language } } }))
    await page.goto('/catalogue?brand=Volkswagen')
    await expect(page.locator('html')).toHaveAttribute('lang', new RegExp(`^${language}`))
    await expect(page.getByText('Golf 2.0 TSI GTI DSG')).toBeVisible()
    const input = page.locator('[data-grid-toolbar] input').first()
    const fits = await input.evaluate((el: HTMLInputElement) => {
      const style = getComputedStyle(el)
      const canvas = document.createElement('canvas').getContext('2d')!
      canvas.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`
      const room = el.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight)
      return { text: el.placeholder, width: canvas.measureText(el.placeholder).width, room }
    })
    expect(fits.width, `«${fits.text}»`).toBeLessThanOrEqual(fits.room)
  })
}

// KAN-1604: the number is the point of «Unbekannt (Code 11)»; the cell showed «Unbekannt …» at 1440 px in every language.
for (const language of ['de', 'fr', 'it', 'en'] as const) {
  test(`/catalogue: a code Nexotec has not mapped is whole, with its number, in ${language} at 1440 px`, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await serve(page)
    await page.route('**/v1/me/preferences/ui', (route) => route.fulfill({ json: { payload: { uiLanguage: language } } }))
    const unmapped = [
      { ...ROWS[0], fuelType: null, unmappedCodes: [{ field: 'fuelType', code: '4' }] },
      { ...ROWS[1], fuelType: null, transmission: null, unmappedCodes: [{ field: 'fuelType', code: '11' }, { field: 'transmission', code: '100' }] },
    ]
    await page.route('**/v1/catalogue/variants?**', (route) =>
      route.fulfill({ json: { items: [...unmapped, ROWS[2]], nextCursor: null, total: 3, totalIsEstimate: false, browseAvailable: true, state: 'ok' } }),
    )
    await page.goto('/catalogue?brand=Volkswagen')
    await expect(page.locator('html')).toHaveAttribute('lang', new RegExp(`^${language}`))
    for (const code of ['4', '11', '100']) {
      const text = page.locator('[data-dg-cell-text]').filter({ hasText: new RegExp(`${code}\\)$`) }).last()
      await expect(text).toBeVisible()
      const drawn = await text.evaluate((element) => {
        const icon = element.parentElement!.querySelector('[data-field-hint]')!.getBoundingClientRect()
        const cell = element.closest('[role="cell"]')!.getBoundingClientRect()
        return { text: element.textContent, needs: element.scrollWidth, has: element.clientWidth, iconRight: icon.right, cellRight: cell.right }
      })
      expect(drawn.needs, `«${drawn.text}»`).toBeLessThanOrEqual(drawn.has)
      expect(drawn.iconRight, 'its hint icon stands inside the cell').toBeLessThanOrEqual(drawn.cellRight)
    }
    // The fuel, the usual one, is read without scrolling sideways.
    await expect(page.locator('[data-field-hint]').first()).toBeInViewport({ ratio: 1 })
    if (process.env.LANE_SHOTS) await page.screenshot({ path: `${process.env.LANE_SHOTS}/catalogue-${language}.png` })
  })
}
