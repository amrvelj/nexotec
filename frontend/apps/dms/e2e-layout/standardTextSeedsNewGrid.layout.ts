import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1207 (UIR-04): Nexotec › Übersetzungen › Standardtext-Vorlagen on the toolbar line in a real browser — «Alle»
// with the count, the search on the line, «Filter», «Ansicht» and refresh; the old search field, category picker and
// «Spalten» are gone. Shown as platform staff with the write (`ui_translations`). `KAN1207_SHOTS=<dir>` also writes
// the ticket's screenshots.

type Lang = 'de' | 'fr' | 'it' | 'en'
const seed = (language: Lang, title: string, edited = false) => ({
  id: `${title}-${language}`, language, title, body: 'Text', shippedTitle: edited ? `${title}.` : title, shippedBody: 'Text', edited,
  active: true, version: 1, updatedAt: '2026-11-02T14:30:00Z', updatedBy: null,
})
const template = (code: string, category: string, appliesTo: string, slot: string, titles: Record<Lang, string>, editedIn?: Lang) => ({
  code, category, appliesTo, slot,
  de: seed('de', titles.de, editedIn === 'de'), fr: seed('fr', titles.fr, editedIn === 'fr'),
  it: seed('it', titles.it, editedIn === 'it'), en: seed('en', titles.en, editedIn === 'en'),
})
const ITEMS = [
  template('offer.intro.standard', 'document', 'offer', 'intro', { de: 'Einleitung der Offerte', fr: "Introduction de l'offre", it: "Introduzione dell'offerta", en: 'Offer introduction' }),
  template('offer.footer.validity', 'document', 'offer', 'footer', { de: 'Gültigkeit der Offerte', fr: "Validité de l'offre", it: "Validità dell'offerta", en: 'Offer validity' }, 'fr'),
  template('email.offer_sent', 'email', 'offer', 'body', { de: 'Offerte versandt', fr: 'Offre envoyée', it: 'Offerta inviata', en: 'Offer sent' }),
  template('sms.vehicle_ready', 'sms', 'vehicle_ready', 'body', { de: 'Fahrzeug abholbereit', fr: 'Véhicule prêt', it: 'Veicolo pronto', en: 'Vehicle ready' }),
]

async function serve(page: Page) {
  await serveStaffSession(page, { writableCapabilities: ['ui_translations'] })
  // Registered after the session's: answered first.
  await page.route('**/v1/platform/standard-text-seeds**', (route) => route.fulfill({ json: { items: ITEMS } }))
}

async function shot(page: Page, name: string) {
  await page.locator('[data-grid-toolbar] input').first().blur()
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/${name}.png` })
}

for (const width of [1440, 1600]) {
  test(`/platform/content/translations?source=standardTexts at ${width} px: «Alle», the search, «Filter», «Ansicht» and refresh on the line`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await serve(page)
    await page.goto('/platform/content/translations?source=standardTexts')
    await expect(page.getByText('offer.intro.standard').first()).toBeVisible()
    await expect(page.getByRole('button', { name: /^Alle, 4\b/ })).toBeVisible()
    await expect(page.locator('[data-grid-toolbar] input')).toHaveCount(1)
    await expect(page.getByRole('button', { name: 'Filter', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Ansicht', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: /^Spalten/ })).toHaveCount(0)
    await shot(page, `kan1207-standard-text-seeds-${width}`)
  })
}

test('/platform/content/translations?source=standardTexts: a link\'s category filter shows the documents, «Alle» keeps counting', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serve(page)
  const filters = JSON.stringify([{ id: 'p', fieldId: 'category', type: 'select', condition: 'is', value: 'document' }])
  await page.goto(`/platform/content/translations?source=standardTexts&filters=${encodeURIComponent(filters)}`)
  await expect(page.getByText('offer.footer.validity').first()).toBeVisible()
  await expect(page.getByText('email.offer_sent')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /^Alle, 4\b/ })).toBeVisible()
  await shot(page, 'kan1207-standard-text-seeds-filtered-1600')
})
