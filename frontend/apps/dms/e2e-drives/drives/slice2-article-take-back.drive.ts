// KAN-1010 PR-5a: the first drive of slice 2, «Ein Artikel am Auftrag, und «Rechnungsbereit»
// zurückgenommen». AS2-02 (KAN-964) built it before the robot existed and described it in its
// hand-over, so this ticket writes it (criterion 6 of KAN-1010).
//
// Who: the test Betrieb's Geschäftsführer, who is also its service advisor (`page`), and its
// technician on a phone-sized window (`phone`).
// What it checks, on the screen and in German (the slice-2 index, tests/aftersales_slice2_checks.py,
// `DRIVES`, and for check 53 the slice-1 index name the checks it covers):
//   - an article of the run's own, made in «Teile», is put on a job: the dialog finds it by its
//     number and proposes its list price with the source; the line says «Artikel», its number,
//     the quantity in its unit and the price (checks 103 and 105, as far as a screen shows them);
//   - the technician's phone lists the part of the job with its name, number and quantity in the
//     unit, and no price (checks 124 and 152);
//   - «Rechnungsbereit» makes version 1 of the package, which holds the article line;
//   - «Rechnungsbereit zurücknehmen» needs a reason; with it the order is accepted again, version 1
//     stays and says who took it back, when and why (slice 1's check 53);
//   - the article added to the accepted job lands on its «Ergänzung 1», which waits for its own
//     answer, while the job keeps its yes and its two blades (check 136, with an article line);
//   - after the yes and a new check, the next «Rechnungsbereit» makes version 2; version 1 is still
//     shown as taken back, and «Teile» lists both article lines.
// What it leaves: one article, one car and one order of its own at «Rechnungsbereit» (version 2),
// the car still in the house, until the Betrieb's next reset (KAN-962). The article is never stocked
// («Ohne Lagerführung»), so no shelf changes.
//
// It needs the Betrieb's starting units (Nexotec's starting set, «Stück»), which arrive with a
// delivery of events: the robot delivers them before the drives (support/robot.ts `prepare`).

import type { Locator, Page } from '@playwright/test'
import { expect, signIn, step, test } from '../support/drive'
import { orderHeader } from '../support/orderHeader'
import { runVin } from '../support/records'

// The seed's package (scripts/seed_test_betrieb_setup.py, SERVICE_PACKAGES): one labour position of
// an hour, category «Mechanik», «Prüfung nötig».
const PACKAGE = 'Bremsbeläge vorne ersetzen'
const LABOUR = 'Bremsbeläge und Bremsscheiben vorne ersetzen'
const ADDITION = `Ergänzung 1: ${PACKAGE}`
// KAN-1299: the list price is typed net, chosen on purpose with the dialog's switch, while P7 keeps
// it «inkl. MWST» (its preset, KAN-1268, ADR-399). At the seed's 8.1 % (VAT_RATE there) CHF 30.00
// net is CHF 32.43 with VAT exactly, so no rounding stands between the side typed, the side kept
// and the order's net figures: CHF 30.00 a piece, CHF 60.00 for two.
const LIST_PRICE = '30.00'
const LIST_PRICE_KEPT = '32.43'
const TWO_NET = '60.00'
const DONE_FOR_REASON = 'Hat am Abend vergessen, «Fertig» zu tippen.'
const TAKE_BACK_REASON = 'Die Kundin möchte bei der Abholung ein drittes Wischerblatt.'
const WHEN = String.raw`\d{2}\.\d{2}\.\d{4},? \d{2}:\d{2}`
const CHF = String.raw`CHF [\d'’]+\.\d{2}`

test('Ein Artikel am Auftrag, und «Rechnungsbereit» zurückgenommen', async ({ page, phone }, testInfo) => {
  const vin = runVin(Date.now())
  // An article of the run's own: its number and name carry the run's eleven digits (records.ts), so
  // a second run before the reset never meets the first one's article.
  const runId = vin.slice(-11)
  const articleNumber = `WB-${runId}`
  const articleName = `Wischerblatt-Set ${runId}`
  const main = page.getByRole('main')
  // The badges under the order's title: the order's state, then the workshop's.
  const badges = main.getByText(`${vin} · Laura Muster`, { exact: true }).locator('xpath=../following-sibling::div[1]')
  let orderNumber = ''

  await step(page, testInfo, 'Der Serviceberater meldet sich an', async () => {
    await signIn(page, 'manager')
  })

  await step(page, testInfo, `Im Teilestamm erfasst er den Artikel «${articleName}»: pro Stück, Listenpreis CHF ${LIST_PRICE} netto eingegeben, gespeichert inkl. MWST`, async () => {
    await page.getByRole('navigation').getByRole('link', { name: 'Teile', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Artikel', exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Neuer Artikel' }).first().click()
    const dialog = page.getByRole('dialog', { name: 'Neuer Artikel' })
    await dialog.getByRole('textbox', { name: 'Artikelnummer', exact: true }).fill(articleNumber)
    await dialog.getByRole('textbox', { name: 'Bezeichnung', exact: true }).fill(articleName)
    await choose(page, dialog.getByRole('textbox', { name: 'Einheit', exact: true }), 'Stück')
    await expect(dialog.getByRole('textbox', { name: 'Art', exact: true })).toHaveValue('Ohne Lagerführung')
    // P7 presets the side «inkl. MWST»; he types this price net, so he says so on the switch first.
    const listSide = dialog.getByRole('radiogroup', { name: 'Listenpreis eingeben: netto oder inkl. MWST' })
    await expect(listSide.getByRole('radio', { name: 'inkl. MWST', exact: true })).toBeChecked()
    await listSide.getByText('netto', { exact: true }).click()
    await expect(listSide.getByRole('radio', { name: 'netto', exact: true })).toBeChecked()
    await dialog.getByRole('textbox', { name: 'Listenpreis (netto)', exact: true }).fill(LIST_PRICE)
    await expect(
      dialog.getByText(`Gespeichert als CHF ${LIST_PRICE_KEPT} inkl. MWST, wie der Betrieb Artikelpreise erfasst.`, { exact: true }),
    ).toBeVisible()
    await dialog.getByRole('button', { name: 'Speichern' }).click()
    await expect(dialog).toBeHidden()
    await expect(main.getByText(articleName, { exact: true })).toBeVisible()
    await expect(main.getByText(new RegExp(`^${articleNumber} · .+ · Stück$`))).toBeVisible()
  })

  await step(page, testInfo, `Laura Muster bringt ein Fahrzeug: er legt den Auftrag mit dem Paket «${PACKAGE}» an`, async () => {
    await page.getByRole('navigation').getByText('Aufträge').click()
    await expect(page.getByRole('heading', { name: 'Werkstattaufträge' })).toBeVisible()
    await page.getByRole('button', { name: 'Neuer Auftrag' }).first().click()
    const dialog = page.getByRole('dialog', { name: 'Neuer Auftrag' })
    await dialog.getByLabel('Kontrollschild, Kontakt, VIN, Marke oder Modell').fill('Muster')
    await dialog.getByRole('option', { name: /Laura Muster/ }).click()
    await dialog.getByRole('button', { name: 'Fahrzeug erfassen' }).click()
    const capture = page.getByRole('dialog', { name: 'Neues Fahrzeug' })
    await capture.getByLabel('VIN').fill(vin)
    await capture.getByRole('button', { name: 'Erstellen' }).click()
    await expect(capture).toBeHidden()
    await dialog.getByRole('button', { name: 'Auftrag anlegen' }).click()
    await expect(dialog).toBeHidden()
    await expect(main.getByText(`${vin} · Laura Muster`)).toBeVisible()
    const number = main.getByText(/^SA-\d{4}-\d{5}$/)
    await expect(number).toBeVisible()
    orderNumber = (await number.textContent())?.trim() ?? ''
    // KAN-1277: a new order's due step is its first group (KAN-950); «Positionen» names it too.
    await expect(orderHeader(main).dueStep).toHaveText('Gruppe hinzufügen')
    await orderHeader(main).dueStep.click()
    const group = page.getByRole('dialog', { name: 'Gruppe hinzufügen' })
    await group.getByLabel('Bezeichnung').fill(PACKAGE)
    await group.getByRole('button', { name: 'Hinzufügen' }).click()
    await expect(group).toBeHidden()
    await jobCard(main, PACKAGE).getByRole('button', { name: 'Position', exact: true }).click()
    const position = page.getByRole('dialog', { name: 'Position hinzufügen' })
    await position.getByText('Aus dem Katalog', { exact: true }).click()
    await position.getByLabel('Paket').click()
    await page.getByRole('option', { name: PACKAGE }).click()
    await position.getByRole('button', { name: 'Speichern' }).click()
    await expect(position).toBeHidden()
    await expect(jobCard(main, PACKAGE).getByRole('row', { name: new RegExp(LABOUR) })).toBeVisible()
  })

  await step(page, testInfo, 'Dazu kommen zwei Wischerblätter: er sucht den Artikel nach seiner Nummer, der Preis kommt vom Listenpreis, so wie er gespeichert ist (inkl. MWST)', async () => {
    const position = await openArticleDialog(page, jobCard(main, PACKAGE), articleNumber)
    await expect(position.getByRole('textbox', { name: 'Bezeichnung' })).toHaveValue(articleName)
    await expect(position.getByRole('textbox', { name: 'Einheit', exact: true })).toHaveValue('Stück')
    // The proposal names the side the list price is kept on; the net figure is worked out from it.
    await expect(position.getByText('Vorschlag: Listenpreis (inkl. MWST)', { exact: true })).toBeVisible()
    await expect(position.getByRole('textbox', { name: /^Preis je Einheit, inkl\. MWST/ })).toHaveValue(`CHF ${LIST_PRICE_KEPT}`)
    await expect(position.getByRole('textbox', { name: /^Preis je Einheit, netto/ })).toHaveValue(`CHF ${LIST_PRICE}`)
    await position.getByRole('textbox', { name: /^Menge/ }).fill('2')
    await position.getByRole('button', { name: 'Speichern' }).click()
    await expect(position).toBeHidden()
    const row = jobCard(main, PACKAGE).getByRole('row', { name: new RegExp(articleName) })
    await expect(row.getByText('Artikel', { exact: true })).toBeVisible()
    await expect(row.getByText(`Art.-Nr. ${articleNumber}`, { exact: true })).toBeVisible()
    await expect(row.getByText('2 Stück', { exact: true })).toBeVisible()
    await expect(row.getByText(`CHF ${LIST_PRICE}`, { exact: true })).toBeVisible()
    await expect(row.getByText(`CHF ${TWO_NET}`, { exact: true })).toBeVisible()
  })

  await step(page, testInfo, 'Laura Muster sagt am Schalter ja, und das Fahrzeug kommt mit 42180 km', async () => {
    await answer(page, main, PACKAGE, 'Angenommen')
    await expect(badges.getByText('Angenommen', { exact: true })).toBeVisible()
    await orderHeader(main).button('Fahrzeug ist da').click()
    const arrival = page.getByRole('dialog', { name: 'Fahrzeug ist da' })
    await arrival.getByLabel('Kilometerstand').fill('42180')
    await arrival.getByRole('button', { name: 'Fahrzeug ist da' }).click()
    await expect(arrival).toBeHidden()
    await expect(badges.getByText('Fahrzeug ist da', { exact: true })).toBeVisible()
  })

  await step(phone, testInfo, 'Der Techniker öffnet die Gruppe am Handy: die Teile stehen mit Nummer und Menge da, ohne Preis', async () => {
    await signIn(phone, 'technician')
    await phone.getByLabel('Fahrzeug im Haus suchen').fill(orderNumber)
    await phone.getByRole('button', { name: new RegExp(`${orderNumber} ${PACKAGE}`) }).click()
    await expect(phone.getByRole('heading', { name: PACKAGE })).toBeVisible()
    await expect(phone.getByText(`${vin} · ${orderNumber}`)).toBeVisible()
    // Check 124: the «Teile» card lists the part of the job, our number and the quantity in its unit.
    const parts = phone.getByTestId('workshop-parts')
    await expect(parts.getByText('Teile', { exact: true })).toBeVisible()
    await expect(parts.getByText(articleName, { exact: true })).toBeVisible()
    await expect(parts.getByText(articleNumber, { exact: true })).toBeVisible()
    await expect(parts.getByText('2 Stück', { exact: true })).toBeVisible()
    // Check 152: no price on the technician's phone.
    await expect(phone.getByText(/CHF/)).toHaveCount(0)
  })

  await step(page, testInfo, 'Am Schalter: die Arbeit ist für den Techniker erledigt, die Kontrolle bestanden', async () => {
    await markDoneForTechnician(page, main)
    await expect(badges.getByText('Arbeit erledigt', { exact: true })).toBeVisible()
    await passQualityCheck(page, main)
    await expect(badges.getByText('Kontrolliert', { exact: true })).toBeVisible()
  })

  await step(page, testInfo, 'Er verrechnet die offerierte Stunde und setzt «Rechnungsbereit»: Version 1 des Pakets hält die Wischerblätter', async () => {
    await main.getByRole('tab', { name: 'Verrechnung' }).click()
    await main.getByLabel('Zeit zum Verrechnen wählen').click()
    await page.getByRole('option', { name: 'Offerierte Zeit (1 h 00 min)' }).click()
    await main.getByRole('button', { name: 'Übernehmen' }).click()
    await expect(main.getByRole('alert', { name: 'Das verhindert «Rechnungsbereit»' })).toBeHidden()
    await setReadyForBilling(page, main)
    await expect(main.getByRole('alert', { name: 'Rechnungsbereit' }).getByText(/Version 1\./)).toBeVisible()
    await expect(badges.getByText('Rechnungsbereit', { exact: true })).toBeVisible()
    // The package holds the article line with its quantity and amount (KAN-1364 writes «· 2 Stück»).
    // One job only: the line names none (KAN-1571).
    const line = packageLine(main, articleName)
    await expect(line).toHaveCount(1)
    await expect(line).toContainText(`${articleName} · 2 Stück`)
    await expect(line).toContainText(`CHF ${TWO_NET}`)
    await expect(line.getByTestId('billing-package-line-job')).toHaveCount(0)
    const versions = main.getByTestId('billing-version')
    await expect(versions).toHaveCount(1)
    await expect(versions.first().getByText('Version 1', { exact: true })).toBeVisible()
  })

  await step(page, testInfo, 'Bei der Abholung will Laura Muster ein drittes Wischerblatt: ohne Grund lässt sich «Rechnungsbereit» nicht zurücknehmen', async () => {
    await main.getByRole('button', { name: 'Rechnungsbereit zurücknehmen' }).click()
    const dialog = page.getByRole('dialog', { name: 'Rechnungsbereit zurücknehmen' })
    await expect(dialog.getByText(/Version 1 des Pakets bleibt erhalten und wird als zurückgenommen markiert/)).toBeVisible()
    await dialog.getByRole('button', { name: 'Zurücknehmen' }).click()
    await expect(dialog.getByText('Warum wird «Rechnungsbereit» zurückgenommen?')).toBeVisible()
    await expect(dialog).toBeVisible()
    await expect(badges.getByText('Rechnungsbereit', { exact: true })).toBeVisible()
  })

  await step(page, testInfo, 'Mit dem Grund ist «Rechnungsbereit» zurückgenommen: der Auftrag ist wieder angenommen, Version 1 bleibt und sagt, wer, wann und warum', async () => {
    const dialog = page.getByRole('dialog', { name: 'Rechnungsbereit zurücknehmen' })
    await dialog.getByLabel('Grund').fill(TAKE_BACK_REASON)
    await dialog.getByRole('button', { name: 'Zurücknehmen' }).click()
    await expect(dialog).toBeHidden()
    // Slice 1's check 53: the order returns to «Angenommen»; the version stays, marked taken back.
    await expect(badges.getByText('Angenommen', { exact: true })).toBeVisible()
    await expect(badges.getByText('Rechnungsbereit', { exact: true })).toHaveCount(0)
    const first = main.getByTestId('billing-version').first()
    await expect(first.getByText('Version 1', { exact: true })).toBeVisible()
    await expect(first.getByText('Zurückgenommen', { exact: true })).toBeVisible()
    await expect(first.getByTestId('billing-version-taken-back')).toHaveText(
      new RegExp(`^Zurückgenommen von Claude Geschäftsführer am ${WHEN}: ${escape(TAKE_BACK_REASON)}$`),
    )
    await first.scrollIntoViewIfNeeded()
  })

  await step(page, testInfo, 'Er setzt ein weiteres Wischerblatt auf die angenommene Gruppe: es kommt in die «Ergänzung 1», die Bremsen bleiben angenommen', async () => {
    await main.getByRole('tab', { name: /^Positionen/ }).click()
    const position = await openArticleDialog(page, jobCard(main, PACKAGE), articleNumber)
    await position.getByRole('textbox', { name: /^Menge/ }).fill('1')
    await position.getByRole('button', { name: 'Speichern' }).click()
    await expect(position).toBeHidden()
    const addition = jobCard(main, ADDITION)
    await expect(addition.getByRole('row', { name: new RegExp(articleName) }).getByText('1 Stück', { exact: true })).toBeVisible()
    await expect(addition.getByText('Wartet auf Antwort', { exact: true })).toBeVisible()
    // Check 136 with an article line: the accepted job keeps its yes and its two blades.
    const accepted = jobCard(main, PACKAGE)
    await expect(accepted.getByText('Angenommen', { exact: true })).toBeVisible()
    await expect(accepted.getByRole('row', { name: new RegExp(articleName) }).getByText('2 Stück', { exact: true })).toBeVisible()
    await addition.scrollIntoViewIfNeeded()
  })

  await step(page, testInfo, 'Laura Muster sagt ja zur Ergänzung; er kontrolliert das Fahrzeug noch einmal', async () => {
    await answer(page, main, ADDITION, 'Angenommen')
    await expect(jobCard(main, ADDITION).getByText('Angenommen', { exact: true })).toBeVisible()
    await main.getByRole('tab', { name: 'Verrechnung' }).click()
    const stop = main.getByRole('alert', { name: 'Das verhindert «Rechnungsbereit»' })
    await expect(stop.getByText('Die Qualitätskontrolle ist offen.')).toBeVisible()
    await main.getByRole('tab', { name: 'Arbeit & Zeit' }).click()
    await passQualityCheck(page, main)
    await expect(badges.getByText('Kontrolliert', { exact: true })).toBeVisible()
    await main.getByRole('tab', { name: 'Verrechnung' }).click()
    // KAN-1365: the step ends on the loaded tab, so its picture shows it (an empty tab hid the stop too).
    await expect(main.getByTestId('billing-tab')).toBeVisible()
    await expect(stop).toBeHidden()
  })

  await step(page, testInfo, 'Er setzt wieder «Rechnungsbereit»: Version 2 gilt, Version 1 bleibt als zurückgenommen sichtbar', async () => {
    await setReadyForBilling(page, main)
    await expect(main.getByRole('alert', { name: 'Rechnungsbereit' }).getByText(/Version 2\./)).toBeVisible()
    await expect(badges.getByText('Rechnungsbereit', { exact: true })).toBeVisible()
    const versions = main.getByTestId('billing-version')
    await expect(versions).toHaveCount(2)
    await expect(versions.nth(0).getByText('Zurückgenommen', { exact: true })).toBeVisible()
    await expect(versions.nth(1).getByText('Version 2', { exact: true })).toBeVisible()
    await expect(versions.nth(1).getByText('Zurückgenommen', { exact: true })).toHaveCount(0)
    await expect(versions.nth(1).getByText(new RegExp(`^${WHEN}, Claude Geschäftsführer, ${CHF}$`))).toBeVisible()
    // KAN-1571: version 2 holds both lines of the article, each under its job (KAN-1364): the two
    // accepted blades under the package's job, the third under «Ergänzung 1: …».
    const lines = packageLine(main, articleName)
    await expect(lines).toHaveCount(2)
    const two = lines.filter({ hasText: '· 2 Stück' })
    await expect(two.getByTestId('billing-package-line-job')).toHaveText(PACKAGE)
    await expect(two).toContainText(`CHF ${TWO_NET}`)
    const one = lines.filter({ hasText: '· 1 Stück' })
    await expect(one.getByTestId('billing-package-line-job')).toHaveText(ADDITION)
    await expect(one).toContainText(`CHF ${LIST_PRICE}`)
    await versions.nth(1).scrollIntoViewIfNeeded()
  })

  await step(page, testInfo, 'Unter «Teile» stehen beide Artikelzeilen des Auftrags, mit Menge und Preis', async () => {
    await main.getByRole('tab', { name: /^Teile/ }).click()
    const lines = main.getByRole('row', { name: new RegExp(articleNumber) })
    await expect(lines).toHaveCount(2)
    await expect(lines.filter({ hasText: '2 Stück' }).getByText(`CHF ${TWO_NET}`, { exact: true })).toBeVisible()
    await expect(lines.filter({ hasText: '1 Stück' }).getByText(`CHF ${LIST_PRICE}`, { exact: true }).first()).toBeVisible()
  })
})

/** The card of one group on «Positionen», found by the title a person reads on it. */
function jobCard(main: Locator, title: string): Locator {
  return main.locator('[data-testid^="job-"]').filter({ has: main.page().getByText(title, { exact: true }) })
}

/**
 * The lines of «Paket zur Verrechnung» naming `text`, each with its quantity, its job where the
 * package holds more than one, and its amount. Found by the line's testid, never by its exact text:
 * the line also says its quantity («… · 2 Stück», KAN-1364; KAN-1571).
 */
function packageLine(main: Locator, text: string): Locator {
  return main.getByTestId('billing-package-line').filter({ hasText: text })
}

/** «Position» on a group, kind «Artikel», the article found by its number and chosen. */
async function openArticleDialog(page: Page, card: Locator, articleNumber: string): Promise<Locator> {
  await card.getByRole('button', { name: 'Position', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Position hinzufügen' })
  await dialog.getByText('Artikel', { exact: true }).click()
  await dialog.getByLabel('Artikel suchen').fill(articleNumber)
  await dialog.getByRole('row', { name: new RegExp(articleNumber) }).click()
  await expect(dialog.getByRole('textbox', { name: 'Artikelnummer' })).toHaveValue(articleNumber)
  return dialog
}

async function answer(page: Page, main: Locator, group: string, choice: string): Promise<void> {
  await orderHeader(main).button('Antwort erfassen').click()
  const dialog = page.getByRole('dialog', { name: 'Antwort erfassen' })
  await choose(page, dialog.getByLabel(`Antwort zu «${group}»`), choice)
  await dialog.getByRole('button', { name: 'Speichern' }).click()
  await expect(dialog).toBeHidden()
}

async function markDoneForTechnician(page: Page, main: Locator): Promise<void> {
  await main.getByRole('tab', { name: 'Arbeit & Zeit' }).click()
  await main.getByRole('button', { name: 'Erledigt für …' }).click()
  const dialog = page.getByRole('dialog', { name: 'Erledigt für einen Techniker' })
  await expect(dialog.getByText(`Position «${LABOUR}»`, { exact: false })).toBeVisible()
  await choose(page, dialog.getByLabel('Techniker'), 'Claude Werkstatt')
  await dialog.getByLabel('Grund').fill(DONE_FOR_REASON)
  await dialog.getByRole('button', { name: 'Als erledigt erfassen' }).click()
  await expect(dialog).toBeHidden()
}

async function passQualityCheck(page: Page, main: Locator): Promise<void> {
  // KAN-1272: the header's filled button and the «Arbeit & Zeit» tab both read «Qualitätskontrolle»
  // since KAN-1173; the check is the order's main action here, so the drive presses the header's.
  const mainButton = orderHeader(main).dueStep
  await expect(mainButton).toHaveText('Qualitätskontrolle')
  await mainButton.click()
  const dialog = page.getByRole('dialog', { name: 'Qualitätskontrolle' })
  await expect(dialog.getByRole('radio', { name: 'Bestanden', exact: true })).toBeChecked()
  await dialog.getByRole('button', { name: 'Kontrolle speichern' }).click()
  await expect(dialog).toBeHidden()
}

async function setReadyForBilling(page: Page, main: Locator): Promise<void> {
  // KAN-1277: the step is the order's main action, and «Verrechnung» names it too.
  await expect(orderHeader(main).dueStep).toHaveText('Rechnungsbereit')
  await orderHeader(main).dueStep.click()
  const confirm = page.getByRole('dialog', { name: 'Rechnungsbereit bestätigen' })
  await confirm.getByRole('button', { name: 'Rechnungsbereit' }).click()
  await expect(confirm).toBeHidden()
}

async function choose(page: Page, select: Locator, option: string): Promise<void> {
  await select.click()
  await page.getByRole('option', { name: option, exact: true }).click()
}

/** A text as a pattern: its dots, brackets and the like read literally. */
function escape(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}
