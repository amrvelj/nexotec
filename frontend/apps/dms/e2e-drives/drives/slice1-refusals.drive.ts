// KAN-1010 PR-3d: what is refused - the desk tries what slice 1 does not allow, and each time the
// screen says why in one sentence (the slice page's section 3 tables).
//
// Who: the test Betrieb's Geschäftsführer, who is also its service advisor (`page`).
// What it checks, on the screen and in German (the slice-1 index, tests/aftersales/
// test_slice1_acceptance_checks.py, names the checks it covers):
//   - a «Gesperrt» contact gets no order, and the refusal names the reason (check 2);
//   - «Rechnungsbereit» lists what stops it, in words, and each reason goes as it is resolved (check 35);
//   - the handover waits for «Rechnungsbereit» (check 39) and a car that is here is not received a
//     second time (check 23);
//   - «Nicht bestanden» needs a note, and a failed check sends the order back to work, marked
//     «Kontrolle nicht bestanden» (check 34);
//   - after the failed check, «Rechnungsbereit» names the open check (check 35).
// What it leaves: one blocked contact of its own with a car, one car and one order of its own back in work,
// until the Betrieb's next reset (KAN-962). The block is set on its own contact, never on a seed one.

import type { Locator, Page } from '@playwright/test'
import { expect, signIn, step, test } from '../support/drive'
import { backToOrder, closingPage, openClosing, openClosingEarly, openSection, orderHeader } from '../support/orderHeader'
import { runVin } from '../support/records'

// The seed's package (scripts/seed_test_betrieb_setup.py, SERVICE_PACKAGES): one labour position of
// an hour, category «Mechanik», «Prüfung nötig».
const PACKAGE = 'Bremsbeläge vorne ersetzen'
const LABOUR = 'Bremsbeläge und Bremsscheiben vorne ersetzen'
const BLOCK_REASON = 'Hat Mitarbeitende beschimpft'
const DONE_FOR_REASON = 'Hat am Abend vergessen, «Fertig» zu tippen.'
const FAIL_NOTE = 'Bremse vorne links quietscht noch.'

test('Was abgelehnt wird: der Schalter versucht, was nicht geht', async ({ page }, testInfo) => {
  const startedAt = Date.now()
  const vin = runVin(startedAt)
  // The blocked contact's car: a VIN of its own, a millisecond on.
  const blockedVin = runVin(startedAt + 1)
  const lastName = `Gesperrt-${vin.slice(-6)}`
  const blocked = `Rolf ${lastName}`
  const main = page.getByRole('main')
  const badges = main.getByText(`${vin} · Laura Muster`, { exact: true }).locator('xpath=../following-sibling::div[1]')
  const stops = main.getByRole('alert', { name: 'Das verhindert «Rechnungsbereit»' })

  await step(page, testInfo, 'Der Serviceberater meldet sich an', async () => {
    await signIn(page, 'manager')
  })

  await step(page, testInfo, `Er erfasst ${blocked} und sperrt ihn, mit Grund`, async () => {
    await page.getByRole('navigation').getByRole('link', { name: 'Kontakte', exact: true }).click()
    await page.getByRole('button', { name: 'Neuer Kontakt' }).first().click()
    const dialog = page.getByRole('dialog', { name: 'Neuer Kontakt' })
    // KAN-1308: one page, «Privatperson» is the type it opens with.
    await dialog.getByLabel('Vorname').fill('Rolf')
    await dialog.getByLabel('Nachname').fill(lastName)
    await dialog.getByRole('button', { name: '+ E-Mail hinzufügen' }).click()
    await dialog.getByRole('textbox', { name: 'Adresse', exact: true }).fill(`rolf.${lastName.toLowerCase()}@testgarage.nexotec-staging.example`)
    await dialog.getByRole('button', { name: 'Speichern' }).click()
    await dialog.getByRole('button', { name: 'Kontakt erstellen' }).click()
    await expect(dialog).toBeHidden()
    await main.getByRole('button', { name: 'Weitere Aktionen' }).click()
    await page.getByRole('menuitem', { name: 'Kontakt sperren…' }).click()
    const block = page.getByRole('dialog', { name: 'Kontakt sperren' })
    await block.getByLabel('Grund').fill(BLOCK_REASON)
    await block.getByRole('button', { name: 'Kontakt sperren' }).click()
    await expect(block).toBeHidden()
    await expect(main.getByText(BLOCK_REASON).first()).toBeVisible()
  })

  await step(page, testInfo, 'Er will für ihn einen Auftrag eröffnen: abgelehnt, mit dem Grund der Sperre', async () => {
    await page.getByRole('navigation').getByText('Aufträge').click()
    await expect(page.getByRole('heading', { name: 'Werkstattaufträge' })).toBeVisible()
    await page.getByRole('button', { name: 'Neuer Auftrag' }).first().click()
    const dialog = page.getByRole('dialog', { name: 'Neuer Auftrag' })
    await dialog.getByLabel('Kontrollschild, Kontakt, VIN, Marke oder Modell').fill(lastName)
    await dialog.getByRole('option', { name: new RegExp(blocked) }).click()
    await dialog.getByRole('button', { name: 'Fahrzeug erfassen' }).click()
    const capture = page.getByRole('dialog', { name: 'Neues Fahrzeug' })
    await capture.getByLabel('VIN').fill(blockedVin)
    await capture.getByRole('button', { name: 'Erstellen' }).click()
    await expect(capture).toBeHidden()
    await dialog.getByRole('button', { name: 'Auftrag anlegen' }).click()
    // Check 2: the refusal names the block's reason; the dialog stays and no order is made.
    await expect(
      dialog.getByText(`Dieser Kontakt ist gesperrt (${BLOCK_REASON}). Für ihn kann kein Werkstattauftrag eröffnet werden.`),
    ).toBeVisible()
  })

  await step(page, testInfo, 'Ein Auftrag für Laura Muster, noch ohne Antwort: «Rechnungsbereit» sagt, was fehlt, und die Übergabe wartet', async () => {
    // He closes the refused dialog and opens a new one.
    await page.getByRole('dialog', { name: 'Neuer Auftrag' }).getByRole('button', { name: 'Abbrechen' }).click()
    await expect(page.getByRole('dialog', { name: 'Neuer Auftrag' })).toBeHidden()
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
    await addPackage(page, main)
    const closing = await openClosingEarly(main)
    // Check 35: each reason in words; pressed all the same, «Rechnungsbereit» says them in the bar.
    await expect(stops.getByRole('listitem')).toHaveText(['Keine Gruppe ist angenommen.', 'Das Fahrzeug ist nicht angenommen.'])
    await expect(closing.mainButton).toHaveText('Rechnungsbereit')
    await closing.mainButton.click()
    await expect(closing.bar.getByRole('alert')).toHaveText('Es fehlt noch: keine Gruppe angenommen, Annahme des Fahrzeugs.')
    // Check 39: no handover before «Rechnungsbereit».
    await expect(main.getByRole('button', { name: 'Fahrzeug übergeben' })).toHaveCount(0)
  })

  await step(page, testInfo, 'Laura Muster sagt ja, das Fahrzeug kommt: ein zweites Mal kann es nicht ankommen', async () => {
    await backToOrder(main)
    await orderHeader(main).button('Antwort erfassen').click()
    const answer = page.getByRole('dialog', { name: 'Antwort erfassen' })
    await answer.getByLabel(`Antwort zu «${PACKAGE}»`).click()
    await page.getByRole('option', { name: 'Angenommen', exact: true }).click()
    await answer.getByRole('button', { name: 'Speichern' }).click()
    await expect(answer).toBeHidden()
    await orderHeader(main).button('Fahrzeug ist da').click()
    const arrival = page.getByRole('dialog', { name: 'Fahrzeug ist da' })
    await arrival.getByLabel('Kilometerstand').fill('42180')
    await arrival.getByRole('button', { name: 'Fahrzeug ist da' }).click()
    await expect(arrival).toBeHidden()
    await expect(badges.getByText('Fahrzeug ist da', { exact: true })).toBeVisible()
    // Check 23: a car that is here is not received a second time.
    await expect(orderHeader(main).button('Fahrzeug ist da')).toHaveCount(0)
    // Check 35: the reasons resolved are gone, the one left stays.
    await openClosingEarly(main)
    await expect(stops.getByText('Die Arbeit ist nicht fertig.')).toBeVisible()
    await expect(stops.getByText('Keine Gruppe ist angenommen.')).toHaveCount(0)
    await expect(stops.getByText('Das Fahrzeug ist nicht angenommen.')).toHaveCount(0)
  })

  await step(page, testInfo, 'Die Arbeit ist erledigt; bei der Kontrolle quietscht die Bremse: «Nicht bestanden» geht nicht ohne Bemerkung', async () => {
    await backToOrder(main)
    const work = await openSection(main, 'Arbeit & Zeit')
    await work.getByRole('button', { name: 'Erledigt für …' }).click()
    const doneFor = page.getByRole('dialog', { name: 'Erledigt für einen Techniker' })
    await choose(page, doneFor.getByLabel('Techniker'), 'Claude Werkstatt')
    await doneFor.getByLabel('Grund').fill(DONE_FOR_REASON)
    await doneFor.getByRole('button', { name: 'Als erledigt erfassen' }).click()
    await expect(doneFor).toBeHidden()
    await expect(badges.getByText('Arbeit erledigt', { exact: true })).toBeVisible()
    // KAN-1266: the check is a card of the page «Abschluss», the step that is due.
    const check = (await openClosing(main)).card('Qualitätskontrolle')
    const failed = check.getByRole('button', { name: 'Nicht bestanden', exact: true })
    await failed.click()
    await expect(failed).toHaveAttribute('aria-pressed', 'true')
    await check.getByRole('button', { name: 'Kontrolle speichern' }).click()
    // Check 34: a failed check needs a note.
    await expect(check.getByText('Bei «Nicht bestanden» ist eine Bemerkung nötig: Was ist nicht in Ordnung?')).toBeVisible()
    await expect(check.getByTestId('quality-check-entry')).toHaveCount(0)
  })

  await step(page, testInfo, 'Mit der Bemerkung: der Auftrag geht zurück in die Arbeit, und «Rechnungsbereit» nennt die offene Kontrolle', async () => {
    const closing = await closingPage(main)
    const check = closing.card('Qualitätskontrolle')
    await check.getByLabel('Was ist nicht in Ordnung?').fill(FAIL_NOTE)
    await check.getByRole('button', { name: 'Kontrolle speichern' }).click()
    await expect(check.getByTestId('quality-check-entry').getByText(FAIL_NOTE, { exact: false })).toBeVisible()
    await expect(closing.bar.getByText(/Kontrolle nicht bestanden \(Nacharbeit\)/)).toBeVisible()
    await backToOrder(main)
    // Check 34: the order is back in work and marked.
    await expect(badges.getByText('In Arbeit', { exact: true })).toBeVisible()
    await expect(badges.getByText('Kontrolle nicht bestanden', { exact: true })).toBeVisible()
    await expect(badges.getByText('Kontrolliert', { exact: true })).toHaveCount(0)
    // Check 39 again, where a person would try it: the car is here, the order is not ready for billing.
    await expect(main.getByRole('button', { name: 'Fahrzeug übergeben' })).toHaveCount(0)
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
  await expect(main.getByRole('row', { name: new RegExp(LABOUR) })).toBeVisible()
}

async function choose(page: Page, select: Locator, option: string): Promise<void> {
  await select.click()
  await page.getByRole('option', { name: option, exact: true }).click()
}
