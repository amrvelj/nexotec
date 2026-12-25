// KAN-1010 PR-3c: the handover with payment - a customer with a Kreditsperre fetches her car, and
// it leaves only once what she owes is paid and recorded. The service advisor does it all at the
// desk, including the work the technician forgot to report done.
//
// Who: the test Betrieb's Geschäftsführer, who is also its service advisor (`page`).
// What it checks, on the screen and in German (the slice-1 index, tests/aftersales/
// test_slice1_acceptance_checks.py, names the checks it covers):
//   - the desk marks the technician's work done for him, with a reason, and the position says for
//     whom, who recorded it and when (check 50);
//   - with a Kreditsperre the payment terms are «Bei Abholung» and cannot be changed (check 38);
//   - the handover asks for the payment: without an amount nothing is sent, an amount below the total
//     is refused with what is missing (KAN-1005 D2 = A), the whole total lets the car go (check 38);
//   - the record keeps the amount, how it was paid, who took it and when (check 52), with who took
//     the car and its mileage.
// What it leaves: one contact with a Kreditsperre, her car and one order of her own, handed over,
// until the Betrieb's next reset (KAN-962). The Kreditsperre is set on her, never on a seed contact,
// so the other drives and a second run find the seed as it was.

import type { Locator, Page } from '@playwright/test'
import { expect, signIn, step, test } from '../support/drive'
import { orderHeader } from '../support/orderHeader'
import { runVin } from '../support/records'

// The seed's package (scripts/seed_test_betrieb_setup.py, SERVICE_PACKAGES): one labour position of
// an hour, category «Mechanik», «Prüfung nötig».
const PACKAGE = 'Bremsbeläge vorne ersetzen'
const LABOUR = 'Bremsbeläge und Bremsscheiben vorne ersetzen'
const CREDIT_REASON = 'Zwei Rechnungen offen seit dem Sommer.'
const DONE_FOR_REASON = 'Hat am Abend vergessen, «Fertig» zu tippen.'
const WHEN = String.raw`\d{2}\.\d{2}\.\d{4},? \d{2}:\d{2}`
const CHF = String.raw`CHF [\d'’]+\.\d{2}`

test('Übergabe mit Zahlung: eine Kundin mit Kreditsperre holt ihr Fahrzeug ab', async ({ page }, testInfo) => {
  const startedAt = Date.now()
  const vin = runVin(startedAt)
  // A surname of the run's own, so the order dialog's search finds her and nobody else.
  const lastName = `Zahler-${vin.slice(-6)}`
  const customer = `Petra ${lastName}`
  const main = page.getByRole('main')
  // The badges under the order's title: the order's state, then the workshop's.
  const badges = main.getByText(`${vin} · ${customer}`, { exact: true }).locator('xpath=../following-sibling::div[1]')
  let packageTotal = ''

  await step(page, testInfo, 'Der Serviceberater meldet sich an', async () => {
    await signIn(page, 'manager')
  })

  await step(page, testInfo, `Eine neue Kundin: er erfasst ${customer} mit E-Mail und Adresse`, async () => {
    await page.getByRole('navigation').getByRole('link', { name: 'Kontakte', exact: true }).click()
    await page.getByRole('button', { name: 'Neuer Kontakt' }).first().click()
    const dialog = page.getByRole('dialog', { name: 'Neuer Kontakt' })
    // KAN-1308: one page, «Privatperson» is the type it opens with.
    await dialog.getByLabel('Vorname').fill('Petra')
    await dialog.getByLabel('Nachname').fill(lastName)
    await dialog.getByRole('button', { name: '+ E-Mail hinzufügen' }).click()
    await dialog.getByRole('textbox', { name: 'Adresse', exact: true }).fill(`petra.${lastName.toLowerCase()}@testgarage.nexotec-staging.example`)
    await dialog.getByRole('button', { name: 'Speichern' }).click()
    await dialog.getByRole('button', { name: 'Weitere Angaben' }).click()
    await dialog.getByLabel('Adresse hinzufügen').check()
    await dialog.getByLabel('Strasse').fill('Werkstattweg')
    await dialog.getByLabel('Hausnr.').fill('7')
    await dialog.getByLabel('PLZ').fill('3011')
    await dialog.getByLabel('Ort').fill('Bern')
    await dialog.getByRole('button', { name: 'Kontakt erstellen' }).click()
    await expect(dialog).toBeHidden()
    await expect(main.getByText(customer, { exact: true }).first()).toBeVisible()
  })

  await step(page, testInfo, 'Die Buchhaltung meldet offene Rechnungen: er setzt eine Kreditsperre mit Grund', async () => {
    await main.getByRole('button', { name: 'Weitere Aktionen' }).click()
    await page.getByRole('menuitem', { name: 'Kreditsperre setzen…' }).click()
    const dialog = page.getByRole('dialog', { name: 'Kreditsperre setzen' })
    await dialog.getByLabel('Grund').fill(CREDIT_REASON)
    await dialog.getByRole('button', { name: 'Kreditsperre setzen' }).click()
    await expect(dialog).toBeHidden()
    await expect(main.getByText(CREDIT_REASON).first()).toBeVisible()
  })

  await step(page, testInfo, 'Sie bringt ihr Fahrzeug: er erfasst es mit der VIN und legt den Auftrag mit dem Paket an', async () => {
    await page.getByRole('navigation').getByText('Aufträge').click()
    await expect(page.getByRole('heading', { name: 'Werkstattaufträge' })).toBeVisible()
    await page.getByRole('button', { name: 'Neuer Auftrag' }).first().click()
    const dialog = page.getByRole('dialog', { name: 'Neuer Auftrag' })
    await dialog.getByLabel('Kontrollschild, Kontakt, VIN, Marke oder Modell').fill(lastName)
    await dialog.getByRole('option', { name: new RegExp(customer) }).click()
    await dialog.getByRole('button', { name: 'Fahrzeug erfassen' }).click()
    const capture = page.getByRole('dialog', { name: 'Neues Fahrzeug' })
    await capture.getByLabel('VIN').fill(vin)
    await capture.getByRole('button', { name: 'Erstellen' }).click()
    await expect(capture).toBeHidden()
    await dialog.getByRole('button', { name: 'Auftrag anlegen' }).click()
    await expect(dialog).toBeHidden()
    await expect(main.getByText(`${vin} · ${customer}`)).toBeVisible()
    await addPackage(page, main)
    await expect(main.getByRole('row', { name: new RegExp(LABOUR) })).toBeVisible()
  })

  await step(page, testInfo, 'Sie sagt am Schalter ja, und das Fahrzeug kommt mit 42180 km', async () => {
    await orderHeader(main).button('Antwort erfassen').click()
    const answer = page.getByRole('dialog', { name: 'Antwort erfassen' })
    await answer.getByLabel(`Antwort zu «${PACKAGE}»`).click()
    await page.getByRole('option', { name: 'Angenommen', exact: true }).click()
    await answer.getByRole('button', { name: 'Speichern' }).click()
    await expect(answer).toBeHidden()
    await expect(badges.getByText('Angenommen', { exact: true })).toBeVisible()
    await orderHeader(main).button('Fahrzeug ist da').click()
    const arrival = page.getByRole('dialog', { name: 'Fahrzeug ist da' })
    await arrival.getByLabel('Kilometerstand').fill('42180')
    await arrival.getByRole('button', { name: 'Fahrzeug ist da' }).click()
    await expect(arrival).toBeHidden()
    await expect(badges.getByText('Fahrzeug ist da', { exact: true })).toBeVisible()
  })

  await step(page, testInfo, 'Der Techniker hat vergessen, «Fertig» zu tippen: der Schalter erfasst die Arbeit für ihn als erledigt, mit Grund', async () => {
    await main.getByRole('tab', { name: 'Arbeit & Zeit' }).click()
    await main.getByRole('button', { name: 'Erledigt für …' }).click()
    const dialog = page.getByRole('dialog', { name: 'Erledigt für einen Techniker' })
    await expect(dialog.getByText(`Position «${LABOUR}»`, { exact: false })).toBeVisible()
    await choose(page, dialog.getByLabel('Techniker'), 'Claude Werkstatt')
    await dialog.getByLabel('Grund').fill(DONE_FOR_REASON)
    await dialog.getByRole('button', { name: 'Als erledigt erfassen' }).click()
    await expect(dialog).toBeHidden()
    // Check 50: the position says for whom, who recorded it and when.
    await expect(
      main.getByText(new RegExp(`^Erledigt für Claude Werkstatt, erfasst von Claude Geschäftsführer am ${WHEN} · Grund: ${escape(DONE_FOR_REASON)}$`)),
    ).toBeVisible()
    await expect(badges.getByText('Arbeit erledigt', { exact: true })).toBeVisible()
  })

  await step(page, testInfo, 'Er kontrolliert das Fahrzeug: bestanden', async () => {
    // KAN-1272: since KAN-1173 the header's filled button and the «Arbeit & Zeit» tab both read
    // «Qualitätskontrolle»; the step is the order's main action, so the drive presses the header's.
    const mainButton = orderHeader(main).dueStep
    await expect(mainButton).toHaveText('Qualitätskontrolle')
    await mainButton.click()
    const dialog = page.getByRole('dialog', { name: 'Qualitätskontrolle' })
    await dialog.getByRole('button', { name: 'Kontrolle speichern' }).click()
    await expect(dialog).toBeHidden()
    await expect(badges.getByText('Kontrolliert', { exact: true })).toBeVisible()
  })

  await step(page, testInfo, 'In der Verrechnung: wegen der Kreditsperre gilt «Bei Abholung», und das lässt sich nicht ändern', async () => {
    await main.getByRole('tab', { name: 'Verrechnung' }).click()
    // Check 38: a Kreditsperre makes the terms «at pick-up», locked.
    await expect(main.getByText('Kreditsperre: «Bei Abholung», nicht änderbar.')).toBeVisible()
    await expect(main.getByRole('textbox', { name: 'Zahlungsbedingungen' })).toHaveValue('Bei Abholung')
    await expect(main.getByRole('textbox', { name: 'Zahlungsbedingungen' })).toBeDisabled()
    await main.getByLabel('Zeit zum Verrechnen wählen').click()
    await page.getByRole('option', { name: 'Offerierte Zeit (1 h 00 min)' }).click()
    await main.getByRole('button', { name: 'Übernehmen' }).click()
    await expect(main.getByRole('alert', { name: 'Das verhindert «Rechnungsbereit»' })).toBeHidden()
  })

  await step(page, testInfo, 'Er setzt «Rechnungsbereit»: das Fahrzeug wartet auf die Kundin', async () => {
    // KAN-1277: the step is the order's main action, and «Verrechnung» names it too.
    await expect(orderHeader(main).dueStep).toHaveText('Rechnungsbereit')
    await orderHeader(main).dueStep.click()
    const confirm = page.getByRole('dialog', { name: 'Rechnungsbereit bestätigen' })
    await confirm.getByRole('button', { name: 'Rechnungsbereit' }).click()
    await expect(confirm).toBeHidden()
    await expect(badges.getByText('Rechnungsbereit', { exact: true })).toBeVisible()
    await expect(badges.getByText('Abholbereit', { exact: true })).toBeVisible()
  })

  await step(page, testInfo, 'Sie holt das Fahrzeug ab: ohne Betrag geht die Übergabe nicht', async () => {
    await orderHeader(main).button('Fahrzeug übergeben').click()
    const dialog = page.getByRole('dialog', { name: 'Fahrzeug übergeben' })
    const total = dialog.getByText(new RegExp(`^Total inkl\\. MWST ${CHF} · Zahlungsbedingungen Bei Abholung$`))
    await expect(total).toBeVisible()
    packageTotal = new RegExp(CHF).exec((await total.textContent()) ?? '')?.[0] ?? ''
    expect(packageTotal, 'the total the dialog shows').toBeTruthy()
    await expect(dialog.getByText(/^Kreditsperre: Zahlung bei Abholung\./)).toBeVisible()
    // KAN-1232: the last reading is this stay's arrival, also before its event reaches the vehicle.
    await expect(dialog.getByTestId('handover-last-mileage')).toHaveText(/Letzter Stand: 42['’]180 km/)
    await expect(dialog.getByRole('radio', { name: `${customer} · Auftraggeber` })).toBeChecked()
    await dialog.getByLabel('Schlüssel übergeben').check()
    await dialog.getByLabel('Kilometerstand').fill('42195')
    await dialog.getByRole('button', { name: 'Übergabe bestätigen' }).click()
    await expect(dialog.getByText('Geben Sie den bezahlten Betrag ein.')).toBeVisible()
    await expect(dialog).toBeVisible()
  })

  await step(page, testInfo, 'Sie will nur CHF 100.00 zahlen: das reicht nicht, und der Dialog sagt, was fehlt', async () => {
    const dialog = page.getByRole('dialog', { name: 'Fahrzeug übergeben' })
    await dialog.getByLabel('Bezahlter Betrag').fill('100')
    await dialog.getByRole('button', { name: 'Übergabe bestätigen' }).click()
    // KAN-1005 D2 = A: with a Kreditsperre the car leaves only once everything is paid.
    await expect(
      dialog.getByText(new RegExp(`^Bezahlt sind CHF 100\\.00, die Aufträge kosten ${escape(packageTotal)}: Es fehlen ${CHF}\\.`)),
    ).toBeVisible()
    await expect(dialog).toBeVisible()
    await expect(badges.getByText('Rechnungsbereit', { exact: true })).toBeVisible()
  })

  await step(page, testInfo, 'Sie zahlt das ganze Total mit Karte: das Fahrzeug geht, die Zahlung ist festgehalten', async () => {
    const dialog = page.getByRole('dialog', { name: 'Fahrzeug übergeben' })
    const amount = dialog.getByLabel('Bezahlter Betrag')
    await amount.clear()
    await amount.fill(packageTotal.replace(/^CHF /, '').replace(/['’]/g, ''))
    await expect(amount).toHaveValue(packageTotal)
    await dialog.getByText('Karte', { exact: true }).click()
    await dialog.getByRole('button', { name: 'Übergabe bestätigen' }).click()
    await expect(dialog).toBeHidden()
    await expect(badges.getByText('Übergeben', { exact: true })).toBeVisible()
    // KAN-1333: the road has ended, so the header carries no main button, not even a greyed one.
    await expect(orderHeader(main).dueStep).toHaveCount(0)
    await expect(orderHeader(main).button('Fahrzeug übergeben')).toHaveCount(0)
    await main.getByRole('tab', { name: 'Annahme' }).click()
    // Check 52: the amount, how, who took it and when.
    const payment = main.getByTestId('departure-payment')
    await expect(payment.getByText(`${packageTotal} · Karte`, { exact: true })).toBeVisible()
    await expect(payment.getByText(new RegExp(`^Entgegengenommen von Claude Geschäftsführer, ${WHEN}$`))).toBeVisible()
    await expect(main.getByTestId('departure-taken-by')).toHaveText(new RegExp(`${customer} · Auftraggeber`))
    await expect(main.getByTestId('departure-mileage')).toHaveText(/42['’]195 km/)
  })
})

async function addPackage(page: Page, main: Locator): Promise<void> {
  // KAN-1277: «Positionen»'s own button, there whether or not the header names the step.
  await main.getByTestId('jobs-add').click()
  const group = page.getByRole('dialog', { name: 'Gruppe hinzufügen' })
  await group.getByLabel('Bezeichnung').fill(PACKAGE)
  await group.getByRole('button', { name: 'Hinzufügen' }).click()
  await expect(group).toBeHidden()
  await main.getByRole('button', { name: 'Position', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Position hinzufügen' })
  await dialog.getByText('Aus dem Katalog', { exact: true }).click()
  await dialog.getByLabel('Paket').click()
  await page.getByRole('option', { name: PACKAGE }).click()
  await dialog.getByRole('button', { name: 'Speichern' }).click()
  await expect(dialog).toBeHidden()
}

async function choose(page: Page, select: Locator, option: string): Promise<void> {
  await select.click()
  await page.getByRole('option', { name: option, exact: true }).click()
}

/** A text as a pattern: its dots, brackets and the like read literally. */
function escape(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}
