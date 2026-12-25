// KAN-1010 PR-3a: a whole working day of slice 1 on the screens, from the new order to
// «Rechnungsbereit» - the day the unattended staging run of KAN-962 (scripts/staging_test_betrieb_run.py)
// does through the API, here as the two people do it: the service advisor at the desk and the
// technician on his phone.
//
// Who: the test Betrieb's Geschäftsführer, who is also its service advisor, in the desk's window
// (`page`); its technician in a phone-sized window of his own (`phone`), signed in by himself.
// What it checks, on the screen and in German (the slice-1 index, tests/aftersales/
// test_slice1_acceptance_checks.py, names the checks it covers):
//   - a package from the Betrieb's catalogue brings its labour with its time, priced at the
//     category's rate (the seed's «Mechanik», CHF 165.00), and the price says who entered it (check 44);
//   - the customer's yes at the desk makes the order «Angenommen» instead of «Entwurf» and says how,
//     who and when (check 4);
//   - the phone finds the order of a car in the house, shows no «CHF» from the search to «Fertig»
//     (check 25), and «Fertig» ends the running clock (check 28);
//   - the work needs its check («Prüfung nötig» in the package, shown on the order's position and on
//     the phone, KAN-1175), the check is saved as passed with its name;
//   - the order's one filled button is the step that is due (KAN-1173, Anto's option A): «Antwort
//     erfassen», then «Fahrzeug ist da» after the yes (step 05), «Qualitätskontrolle» once the work is
//     done (step 11), «Rechnungsbereit» after the check (step 13), then «Fahrzeug übergeben»;
//   - «Rechnungsbereit» waits for the time to bill and says so; once set, the package shows the
//     order's total (check 14) and keeps the date, the invoice recipient with the address and the
//     car with its VIN and mileage (check 54).
// What it leaves: one car and one order of its own at «Rechnungsbereit», the car still in the house,
// until the Betrieb's next reset (KAN-962).

import type { Locator, Page } from '@playwright/test'
import { expect, signIn, step, test } from '../support/drive'
import { openSection, orderHeader } from '../support/orderHeader'
import { runVin } from '../support/records'

// The seed's package (scripts/seed_test_betrieb_setup.py, SERVICE_PACKAGES): one labour position of
// an hour, category «Mechanik», «Prüfung nötig».
const PACKAGE = 'Bremsbeläge vorne ersetzen'
const LABOUR = 'Bremsbeläge und Bremsscheiben vorne ersetzen'
// The seed's net rate of «Mechanik» (LABOUR_RATES there), as the position's «Preis netto» shows it.
const MECHANIK_RATE = 'CHF 165.00'

test('Ein Werkstatttag: vom Auftrag bis «Rechnungsbereit»', async ({ page, phone }, testInfo) => {
  const vin = runVin(Date.now())
  const main = page.getByRole('main')
  // The badges under the order's title: the order's state, then the workshop's.
  const badges = main.getByText(`${vin} · Laura Muster`, { exact: true }).locator('xpath=../following-sibling::div[1]')
  // KAN-1173: the header's one filled button, the step that is due.
  const mainButton = orderHeader(main).dueStep
  let orderNumber = ''
  let orderTotal = ''

  await step(page, testInfo, 'Der Serviceberater meldet sich an', async () => {
    await signIn(page, 'manager')
  })

  await step(page, testInfo, 'Laura Muster bringt ein Fahrzeug: er erfasst es mit der VIN und legt den Auftrag an', async () => {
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
    await expect(badges.getByText('Entwurf', { exact: true })).toBeVisible()
  })

  await step(page, testInfo, `Er legt die Gruppe «${PACKAGE}» an`, async () => {
    // KAN-1277: a new order's due step is its first group (KAN-950); «Positionen» names it too.
    await expect(orderHeader(main).dueStep).toHaveText('Gruppe hinzufügen')
    await orderHeader(main).dueStep.click()
    const dialog = page.getByRole('dialog', { name: 'Gruppe hinzufügen' })
    await dialog.getByLabel('Bezeichnung').fill(PACKAGE)
    await dialog.getByRole('button', { name: 'Hinzufügen' }).click()
    await expect(dialog).toBeHidden()
    await expect(main.getByText(PACKAGE, { exact: true })).toBeVisible()
    await expect(main.getByText('Noch keine Position.')).toBeVisible()
  })

  await step(page, testInfo, 'Er nimmt das Paket aus dem Katalog: die Arbeit kommt mit ihrer Zeit und ihrem Stundensatz', async () => {
    await main.getByRole('button', { name: 'Position', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Position hinzufügen' })
    // The choice of the kind is a segmented control: a person clicks its label.
    await dialog.getByText('Aus dem Katalog', { exact: true }).click()
    await dialog.getByLabel('Paket').click()
    await page.getByRole('option', { name: PACKAGE }).click()
    await expect(dialog.getByText(`${LABOUR} · 1 h`)).toBeVisible()
    await dialog.getByRole('button', { name: 'Speichern' }).click()
    await expect(dialog).toBeHidden()
    const row = main.getByRole('row', { name: new RegExp(LABOUR) })
    await expect(row.getByText('nach Zeit · Mechanik')).toBeVisible()
    // KAN-1175: the package's «Prüfung nötig» shows on the position's row, as in the catalogue.
    await expect(row.getByText('Prüfung nötig', { exact: true })).toBeVisible()
    await expect(row.getByText(/^Preis erfasst von Claude Geschäftsführer, \d{2}\.\d{2}\.\d{4} \d{2}:\d{2}$/)).toBeVisible()
    // Art, Bezeichnung, Menge, Preis netto: an hour at the category's rate (check 44).
    await expect(row.getByRole('cell').nth(2)).toHaveText('1 h')
    await expect(row.getByRole('cell').nth(3)).toHaveText(MECHANIK_RATE)
    // The order's total for the customer, to compare with the package once it is made (check 14).
    orderTotal = await amountBeside(main, 'Total')
  })

  await step(page, testInfo, 'Laura Muster sagt am Schalter ja', async () => {
    await expect(mainButton).toHaveText('Antwort erfassen')
    await mainButton.click()
    const dialog = page.getByRole('dialog', { name: 'Antwort erfassen' })
    await expect(dialog.getByLabel('Antwort kam')).toHaveValue('am Schalter')
    await dialog.getByLabel(`Antwort zu «${PACKAGE}»`).click()
    await page.getByRole('option', { name: 'Angenommen' }).click()
    await dialog.getByRole('button', { name: 'Speichern' }).click()
    await expect(dialog).toBeHidden()
    await expect(main.getByText(/^Angenommen am Schalter · Claude Geschäftsführer · \d{2}\.\d{2}\.\d{4} \d{2}:\d{2}$/)).toBeVisible()
    // Check 4: the order itself is accepted now, no longer a draft.
    await expect(badges.getByText('Angenommen', { exact: true })).toBeVisible()
    await expect(badges.getByText('Entwurf', { exact: true })).toHaveCount(0)
    // KAN-1173: every answer is in, the car is not here yet — the next step is its arrival.
    await expect(mainButton).toHaveText('Fahrzeug ist da')
  })

  await step(page, testInfo, 'Das Fahrzeug kommt mit 42180 km', async () => {
    await mainButton.click()
    const arrival = page.getByRole('dialog', { name: 'Fahrzeug ist da' })
    await arrival.getByLabel('Kilometerstand').fill('42180')
    await arrival.getByRole('button', { name: 'Fahrzeug ist da' }).click()
    await expect(arrival).toBeHidden()
    await expect(badges.getByText('Fahrzeug ist da', { exact: true })).toBeVisible()
    // KAN-1266: the car is here and the work not done: nothing is due at the desk.
    await expect(mainButton).toHaveCount(0)
  })

  await step(phone, testInfo, 'Der Techniker meldet sich am Handy an', async () => {
    await signIn(phone, 'technician')
    await expect(phone.getByText('Claude Werkstatt')).toBeVisible()
  })

  await step(phone, testInfo, 'Er sucht den Auftrag und öffnet die Gruppe: kein Preis auf dem Handy', async () => {
    await phone.getByLabel('Fahrzeug im Haus suchen').fill(orderNumber)
    const card = phone.getByRole('button', { name: new RegExp(`${orderNumber} ${PACKAGE}`) })
    await expect(card.getByText('0 von 1 Positionen erledigt')).toBeVisible()
    await expectNoPrice(phone)
    await card.click()
    await expect(phone.getByRole('heading', { name: PACKAGE })).toBeVisible()
    await expect(phone.getByText(`${vin} · ${orderNumber}`)).toBeVisible()
    await expect(phone.getByText(LABOUR)).toBeVisible()
    // KAN-1175: the technician sees that the work waits for its check.
    await expect(phone.getByTestId('workshop-position').getByText('Prüfung nötig', { exact: true })).toBeVisible()
    await expectNoPrice(phone)
  })

  await step(phone, testInfo, 'Er stempelt ein', async () => {
    await phone.getByRole('button', { name: 'Start' }).click()
    await expect(phone.getByRole('button', { name: /^Stopp · \d{2}:\d{2}$/ })).toBeVisible()
    await expect(phone.getByText(new RegExp(`^${LABOUR} · \\d{2}:\\d{2}–läuft$`))).toBeVisible()
    await expectNoPrice(phone)
  })

  await step(phone, testInfo, 'Er meldet die Arbeit fertig: die Uhr hält an', async () => {
    await phone.getByRole('button', { name: 'Fertig' }).click()
    await expect(phone.getByText(/^Erledigt von Claude Werkstatt um \d{2}:\d{2}$/)).toBeVisible()
    await expect(phone.getByRole('button', { name: 'Wieder öffnen' })).toBeVisible()
    // Check 28: «Fertig» ends the clock - today's time of the group has an end, none runs.
    await expect(phone.getByText(new RegExp(`^${LABOUR} · \\d{2}:\\d{2}–\\d{2}:\\d{2} · \\d+ min$`))).toBeVisible()
    await expect(phone.getByText(/läuft/)).toHaveCount(0)
    await expectNoPrice(phone)
  })

  await step(page, testInfo, 'Am Schalter: die Arbeit ist erledigt, die Kontrolle steht an', async () => {
    // The desk's window shows what it read last; the advisor opens the order afresh.
    await page.reload()
    await expect(badges.getByText('Arbeit erledigt', { exact: true })).toBeVisible()
    const work = await openSection(main, 'Arbeit & Zeit')
    await expect(work.getByText(/^Erledigt: Claude Werkstatt, \d{2}\.\d{2}\.\d{4} \d{2}:\d{2}$/)).toBeVisible()
    await expect(work.getByText('Noch keine Qualitätskontrolle.')).toBeVisible()
    // KAN-1173: the work is done and its check is due — the main button is the check.
    await expect(mainButton).toHaveText('Qualitätskontrolle')
  })

  await step(page, testInfo, 'Er kontrolliert das Fahrzeug: bestanden', async () => {
    await mainButton.click()
    const dialog = page.getByRole('dialog', { name: 'Qualitätskontrolle' })
    await expect(dialog.getByRole('radio', { name: 'Bestanden', exact: true })).toBeChecked()
    await dialog.getByRole('button', { name: 'Kontrolle speichern' }).click()
    await expect(dialog).toBeHidden()
    await expect(badges.getByText('Kontrolliert', { exact: true })).toBeVisible()
    const work = await openSection(main, 'Arbeit & Zeit')
    await expect(work.getByText('Bestanden', { exact: true })).toBeVisible()
    await expect(work.getByText('Claude Geschäftsführer', { exact: true })).toBeVisible()
    // KAN-1173: after the check, only «Rechnungsbereit» is left — the main button, above the fold.
    await expect(mainButton).toHaveText('Rechnungsbereit')
  })

  await step(page, testInfo, 'In der Verrechnung fehlt nur noch die Zeit: er verrechnet die offerierte Stunde', async () => {
    const billing = await openSection(main, 'Verrechnung')
    const stop = main.getByRole('alert', { name: 'Das verhindert «Rechnungsbereit»' })
    await expect(stop.getByText('Bei einer Position nach Zeit ist die Zeit zum Verrechnen nicht gewählt.')).toBeVisible()
    await main.getByLabel('Zeit zum Verrechnen wählen').click()
    await page.getByRole('option', { name: 'Offerierte Zeit (1 h 00 min)' }).click()
    await main.getByRole('button', { name: 'Übernehmen' }).click()
    await expect(stop).toBeHidden()
    const row = billing.getByRole('row', { name: new RegExp(LABOUR) })
    await expect(row.getByText('Offeriert', { exact: true })).toBeVisible()
  })

  await step(page, testInfo, 'Er setzt «Rechnungsbereit»: das Paket ist gespeichert und zeigt das Total des Auftrags', async () => {
    // KAN-1173: the header's «Rechnungsbereit» runs the button of the section «Verrechnung».
    await expect(mainButton).toHaveText('Rechnungsbereit')
    await mainButton.click()
    const confirm = page.getByRole('dialog', { name: 'Rechnungsbereit bestätigen' })
    await expect(confirm.getByText(`Das Paket über ${orderTotal} wird erstellt.`, { exact: false })).toBeVisible()
    await confirm.getByRole('button', { name: 'Rechnungsbereit' }).click()
    await expect(confirm).toBeHidden()
    const ready = main.getByRole('alert', { name: 'Rechnungsbereit' })
    await expect(ready.getByText(/Das Paket ist gespeichert und ändert sich nicht mehr\. Version 1\./)).toBeVisible()
    // Check 14: the package's total is the order's.
    expect(await amountBeside(main.getByRole('region', { name: 'Verrechnung' }), 'Total')).toBe(orderTotal)
    // Check 54: what the package keeps, as it was at this moment.
    await expect(main.getByText(/^Datum der Arbeit: \d{2}\.\d{2}\.\d{4}$/)).toBeVisible()
    await expect(main.getByText(/^Rechnungsempfänger: Laura Muster, Musterweg 5, 3012 Bern/)).toBeVisible()
    await expect(main.getByText(new RegExp(`^Fahrzeug: ohne Kontrollschild, VIN ${vin}, Kilometerstand 42['’]180 km$`))).toBeVisible()
    // The order is ready for billing and the car waits for its customer; nothing can be changed.
    await expect(badges.getByText('Rechnungsbereit', { exact: true })).toBeVisible()
    await expect(badges.getByText('Abholbereit', { exact: true })).toBeVisible()
    // KAN-1173: the next step is the handover; «Antwort erfassen» is no longer in the header.
    await expect(mainButton).toHaveText('Fahrzeug übergeben')
    await expect(main.getByRole('button', { name: 'Antwort erfassen' })).toHaveCount(0)
  })
})

/** The amount a person reads beside a label of a totals list («Total  CHF 178.35»): the one label
 * on the screen, and the amount in its line. */
async function amountBeside(scope: Locator, label: string): Promise<string> {
  const labelled = scope.getByText(label, { exact: true })
  await expect(labelled).toHaveCount(1)
  const line = (await labelled.locator('xpath=..').textContent()) ?? ''
  const amount = /CHF [\d'’]+\.\d{2}/.exec(line)?.[0]
  expect(amount, `the amount beside «${label}»`).toBeTruthy()
  return amount ?? ''
}

/** Check 25, as far as a screen shows it: no amount in francs on the technician's phone. */
async function expectNoPrice(phone: Page): Promise<void> {
  await expect(phone.getByText(/CHF/)).toHaveCount(0)
}
