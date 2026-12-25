import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1207 (UIR-04): Verwaltung › Standardtexte on the toolbar line in a real browser — the six categories as its
// tabs with their counts, «Filter», «Ansicht» and refresh; «Spalten» is gone and the library draws no search box.
// The Betrieb writes its documents and e-mails, so «Neuer Text» shows. `KAN1207_SHOTS=<dir>` also writes the
// ticket's screenshots.

const text = (id: string, code: string, category: string, appliesTo: string, slot: string, language: string, title: string, overrides: Record<string, unknown> = {}) => ({
  id, dealershipId: null, locationId: null, scope: 'dealership', code, category, appliesTo, slot, language, title, body: '',
  source: 'platform_seed', overriddenFromId: null, seedChanged: false, isDefault: true, active: true, sortOrder: 10, templateApproved: false,
  providerTemplateId: null, version: 1, updatedAt: '2026-11-02T14:30:00Z', ...overrides,
})
const fourLanguages = (code: string, category: string, appliesTo: string, slot: string, title: string, overrides: Record<string, unknown> = {}) =>
  ['de', 'fr', 'it', 'en'].map((language) => text(`${code}-${language}`, code, category, appliesTo, slot, language, title, overrides))
const ITEMS = [
  ...fourLanguages('offer.intro.standard', 'document', 'offer', 'intro', 'Einleitung der Offerte'),
  ...fourLanguages('offer.footer.validity', 'document', 'offer', 'footer', 'Gültigkeit der Offerte'),
  ...fourLanguages('contract.terms.standard', 'document', 'contract', 'terms', 'Vertragsbedingungen'),
  text('invoice.closing.own-de', 'invoice.closing.own', 'document', 'invoice', 'closing', 'de', 'Dank auf der Rechnung', {
    source: 'dealer', dealershipId: 'dealership-1', isDefault: false,
  }),
  ...fourLanguages('email.offer_sent', 'email', 'offer', 'body', 'Offerte versandt'),
]
const REGISTRY = {
  placeholders: [],
  targets: [
    { category: 'document', appliesTo: 'offer', slots: ['intro', 'footer'], placeholders: [] },
    { category: 'email', appliesTo: 'offer', slots: ['body'], placeholders: [] },
  ],
}

async function serve(page: Page) {
  await serveStaffSession(page)
  // Registered after the session's: answered first.
  await page.route('**/v1/dealerships/dealership-1/standard-texts', (route) => route.fulfill({ json: { items: ITEMS, writableCategories: ['document', 'email'] } }))
  await page.route('**/v1/standard-text-registry', (route) => route.fulfill({ json: REGISTRY }))
}

async function shot(page: Page, name: string) {
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/${name}.png` })
}

for (const width of [1440, 1600]) {
  test(`/administration/business/texts at ${width} px: the six categories as tabs, «Filter», «Ansicht» and refresh on the line`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await serve(page)
    await page.goto('/administration/business/texts')
    await expect(page.getByText('Einleitung der Offerte').first()).toBeVisible()
    await expect(page.getByRole('button', { name: /^Dokumente, 4\b/ })).toBeVisible()
    await expect(page.getByRole('button', { name: /^E-Mail, 1\b/ })).toBeVisible()
    await expect(page.getByRole('button', { name: /^Werkstatt, 0\b/ })).toBeVisible()
    await expect(page.locator('[data-grid-toolbar] input')).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Filter', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Ansicht', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Aktualisieren', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: /^Spalten/ })).toHaveCount(0)
    await shot(page, `kan1207-standard-texts-${width}`)
  })
}

test('/administration/business/texts: a link\'s origin filter shows the Betrieb\'s own text, the tab keeps counting every text', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serve(page)
  const filters = JSON.stringify([{ id: 'p', fieldId: 'source', type: 'select', condition: 'is', value: 'own' }])
  await page.goto(`/administration/business/texts?filters=${encodeURIComponent(filters)}`)
  await expect(page.getByText('Dank auf der Rechnung').first()).toBeVisible()
  await expect(page.getByText('Einleitung der Offerte')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /^Dokumente, 4\b/ })).toBeVisible()
  await shot(page, 'kan1207-standard-texts-filtered-1600')
})

test('/administration/business/texts: a failed read keeps the tab line and refresh and says it once, never that a category is empty', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serveStaffSession(page)
  await page.route('**/v1/dealerships/dealership-1/standard-texts', (route) => route.fulfill({ status: 403, json: { code: 'forbidden', message: 'x' } }))
  await page.route('**/v1/standard-text-registry', (route) => route.fulfill({ json: REGISTRY }))
  await page.goto('/administration/business/texts')
  await expect(page.getByText('Die Standardtexte konnten nicht geladen werden.').first()).toBeVisible()
  await expect(page.getByRole('button', { name: /^Dokumente/ })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Aktualisieren', exact: true })).toBeVisible()
  await expect(page.getByText('In dieser Kategorie gibt es noch keine Texte.')).toHaveCount(0)
  await shot(page, 'kan1207-standard-texts-load-error-1600')
})
