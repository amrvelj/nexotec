import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1207 (UIR-04, ADR-430): Nexotec › Übersetzungen › UI-Texte on the toolbar line in a real browser — «Alle» with
// the catalogue's count, the search on the line, «Filter», «Ansicht» and refresh; the old search field, area picker,
// «Nur bearbeitete» switch and «Spalten» are gone. Shown as platform staff with the write (`ui_translations`).
// `KAN1207_SHOTS=<dir>` also writes the ticket's screenshots.

type Lang = 'de' | 'fr' | 'it' | 'en'
const value = (namespace: string, key: string, language: Lang, text: string, source = 'bundle_seed') => ({
  id: `${namespace}.${key}-${language}`, namespace, key, language, value: text, seedValue: text, source, version: 1,
  updatedAt: '2026-11-02T14:30:00Z', updatedBy: null,
})
const entry = (namespace: string, key: string, texts: Record<Lang, string>, edited = false) => ({
  namespace, key,
  de: value(namespace, key, 'de', texts.de, edited ? 'platform' : 'bundle_seed'), fr: value(namespace, key, 'fr', texts.fr),
  it: value(namespace, key, 'it', texts.it), en: value(namespace, key, 'en', texts.en),
})
const KEYS = [
  entry('common', 'save', { de: 'Speichern', fr: 'Enregistrer', it: 'Salva', en: 'Save' }),
  entry('common', 'cancel', { de: 'Abbrechen', fr: 'Annuler', it: 'Annulla', en: 'Cancel' }),
  entry('common', 'refresh', { de: 'Aktualisieren', fr: 'Actualiser', it: 'Aggiorna', en: 'Refresh' }),
  entry('shell', 'nav.business', { de: 'Betrieb', fr: 'Entreprise', it: 'Azienda', en: 'Business' }, true),
  entry('shell', 'nav.locations', { de: 'Standorte', fr: 'Sites', it: 'Sedi', en: 'Locations' }),
]

async function serve(page: Page) {
  await serveStaffSession(page, { writableCapabilities: ['ui_translations'] })
  // Registered after the session's: answered first. The server narrows the area and «bearbeitet».
  await page.route('**/v1/platform/ui-translations?**', (route) => {
    const params = new URL(route.request().url()).searchParams
    const namespace = params.get('namespace')
    const edited = params.get('edited') === 'true'
    const items = KEYS.filter((k) => (!namespace || k.namespace === namespace) && (!edited || k.de.source === 'platform'))
    return route.fulfill({ json: { items, nextCursor: null, total: items.length, totalIsEstimate: false } })
  })
  await page.route('**/v1/platform/ui-translations/namespaces', (route) => route.fulfill({ json: { items: ['common', 'shell'] } }))
  await page.route('**/v1/platform/ui-translations/missing**', (route) => route.fulfill({ json: { items: [] } }))
}

async function shot(page: Page, name: string) {
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/${name}.png` })
}

for (const width of [1440, 1600]) {
  test(`/platform/content/translations at ${width} px: «Alle» with the count, the search, «Filter», «Ansicht» and refresh on the line`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await serve(page)
    await page.goto('/platform/content/translations')
    await expect(page.getByText('common.save').first()).toBeVisible()
    await expect(page.locator('[data-grid-toolbar]').first().getByRole('button', { name: /^Alle, 5\b/ })).toBeVisible()
    await expect(page.locator('[data-grid-toolbar] input')).toHaveCount(1) // the keys' search; the log has none
    // The tab holds two toolbar lines since KAN-1207: the keys' first, the missing-key log's below.
    const keysLine = page.locator('[data-grid-toolbar]').first()
    await expect(keysLine.getByRole('button', { name: 'Filter', exact: true })).toBeVisible()
    await expect(keysLine.getByRole('button', { name: 'Ansicht', exact: true })).toBeVisible()
    await expect(keysLine.getByRole('button', { name: 'Aktualisieren', exact: true })).toBeVisible()
    await expect(page.getByRole('checkbox', { name: 'Nur bearbeitete' })).toHaveCount(0)
    await page.locator('[data-grid-toolbar] input').first().blur()
    await shot(page, `kan1207-ui-strings-${width}`)
  })
}

test('/platform/content/translations: a link\'s «Bearbeitet» filter shows the edited key, «Alle» keeps counting the catalogue', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serve(page)
  const filters = JSON.stringify([{ id: 'p', fieldId: 'edited', type: 'select', condition: 'is', value: 'yes' }])
  await page.goto(`/platform/content/translations?filters=${encodeURIComponent(filters)}`)
  await expect(page.getByText('shell.nav.business').first()).toBeVisible()
  await expect(page.getByText('common.save')).toHaveCount(0)
  await expect(page.locator('[data-grid-toolbar]').first().getByRole('button', { name: /^Alle, 5\b/ })).toBeVisible()
  await page.locator('[data-grid-toolbar] input').first().blur()
  await shot(page, 'kan1207-ui-strings-filtered-1600')
})
