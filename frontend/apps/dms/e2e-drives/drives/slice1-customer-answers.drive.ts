// KAN-1010 PR-3b: the customer answers - yes to one group, no to another, and later yes to an
// addition on the group he accepted. The service advisor does it all at the desk.
//
// Who: the test Betrieb's Geschäftsführer, who is also its service advisor (`page`).
// What it checks, on the screen and in German (the slice-1 index, tests/aftersales/
// test_slice1_acceptance_checks.py, names the checks it covers):
//   - a no needs a note: the dialog says so, stays open, and the order is still «Entwurf»;
//   - one yes is enough: the order is «Angenommen» (check 4), the declined group reads «Abgelehnt»
//     and the answer says how, who and when;
//   - a declined group offers «Gruppe löschen», an accepted one shows it disabled (table 3.2);
//   - a position added to the accepted group does not change what the customer accepted: it opens
//     «Ergänzung 1» of that group, which waits for its own answer and says what it costs more than
//     accepted, while the accepted group keeps its yes (check 5 as slice 2's check 136 replaced it);
//   - the customer's yes by phone accepts the addition, and the answer says «per Telefon».
// What it leaves: one car and one order of its own, accepted, the car not received, until the
// Betrieb's next reset (KAN-962).

import type { Locator, Page } from '@playwright/test'
import { expect, signIn, step, test } from '../support/drive'
import { orderHeader } from '../support/orderHeader'
import { runVin } from '../support/records'

// The seed's package (scripts/seed_test_betrieb_setup.py, SERVICE_PACKAGES): one labour position of
// an hour, category «Mechanik».
const BRAKES = 'Bremsbeläge vorne ersetzen'
// Two groups the drive types itself, each with half an hour of «Mechanik» by time.
const WIPERS = 'Scheibenwischer ersetzen'
const WIPER_WORK = 'Wischerblätter vorne und hinten ersetzen'
const FLUID_WORK = 'Bremsflüssigkeit wechseln'
const ADDITION = `Ergänzung 1: ${BRAKES}`
const DECLINE_NOTE = 'Kunde ersetzt die Wischerblätter selbst.'
const WHEN = String.raw`\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}`

test('Der Kunde antwortet: ja, nein und eine Ergänzung', async ({ page }, testInfo) => {
  const vin = runVin(Date.now())
  const main = page.getByRole('main')
  // The badges under the order's title: the order's state, then the workshop's.
  const badges = main.getByText(`${vin} · Laura Muster`, { exact: true }).locator('xpath=../following-sibling::div[1]')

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
    await expect(badges.getByText('Entwurf', { exact: true })).toBeVisible()
  })

  await step(page, testInfo, `Er legt die Gruppe «${BRAKES}» an und nimmt das Paket aus dem Katalog`, async () => {
    await addGroup(page, main, BRAKES)
    await jobCard(main, BRAKES).getByRole('button', { name: 'Position', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Position hinzufügen' })
    await dialog.getByText('Aus dem Katalog', { exact: true }).click()
    await dialog.getByLabel('Paket').click()
    await page.getByRole('option', { name: BRAKES }).click()
    await dialog.getByRole('button', { name: 'Speichern' }).click()
    await expect(dialog).toBeHidden()
    await expect(jobCard(main, BRAKES).getByRole('row', { name: /Bremsbeläge und Bremsscheiben vorne ersetzen/ })).toBeVisible()
  })

  await step(page, testInfo, `Er legt die Gruppe «${WIPERS}» an, mit einer halben Stunde Arbeit`, async () => {
    await addGroup(page, main, WIPERS)
    await addLabour(page, jobCard(main, WIPERS), WIPER_WORK)
    await expect(jobCard(main, WIPERS).getByRole('row', { name: new RegExp(WIPER_WORK) })).toBeVisible()
  })

  await step(page, testInfo, 'Laura Muster sagt am Schalter ja zu den Bremsen und nein zu den Wischern: ohne Notiz geht das Nein nicht', async () => {
    await orderHeader(main).button('Antwort erfassen').click()
    const dialog = page.getByRole('dialog', { name: 'Antwort erfassen' })
    await expect(dialog.getByLabel('Antwort kam')).toHaveValue('am Schalter')
    await choose(page, dialog.getByLabel(`Antwort zu «${BRAKES}»`), 'Angenommen')
    await choose(page, dialog.getByLabel(`Antwort zu «${WIPERS}»`), 'Abgelehnt')
    await dialog.getByRole('button', { name: 'Speichern' }).click()
    await expect(dialog.getByText('Eine Ablehnung braucht eine Notiz.')).toBeVisible()
    await expect(dialog).toBeVisible()
    // Nothing was saved: the order behind the dialog is still a draft.
    await expect(badges.getByText('Entwurf', { exact: true })).toBeVisible()
  })

  await step(page, testInfo, 'Mit der Notiz ist die Antwort gespeichert: der Auftrag ist angenommen, die Wischer sind abgelehnt', async () => {
    const dialog = page.getByRole('dialog', { name: 'Antwort erfassen' })
    await dialog.getByLabel(`Notiz zu «${WIPERS}»`).fill(DECLINE_NOTE)
    await dialog.getByRole('button', { name: 'Speichern' }).click()
    await expect(dialog).toBeHidden()
    // Check 4: one accepted group accepts the order.
    await expect(badges.getByText('Angenommen', { exact: true })).toBeVisible()
    await expect(badges.getByText('Entwurf', { exact: true })).toHaveCount(0)
    const brakes = jobCard(main, BRAKES)
    await expect(brakes.getByText('Angenommen', { exact: true })).toBeVisible()
    await expect(brakes.getByText(new RegExp(`^Angenommen am Schalter · Claude Geschäftsführer · ${WHEN}$`))).toBeVisible()
    const wipers = jobCard(main, WIPERS)
    await expect(wipers.getByText('Abgelehnt', { exact: true })).toBeVisible()
    await expect(wipers.getByText(new RegExp(`^Abgelehnt am Schalter · Claude Geschäftsführer · ${WHEN}$`))).toBeVisible()
    // Table 3.2: a declined group may be deleted, an accepted one not - the button says so.
    await expect(wipers.getByRole('button', { name: 'Gruppe löschen' })).toBeEnabled()
    await expect(brakes.getByRole('button', { name: 'Gruppe löschen' })).toBeDisabled()
  })

  await step(page, testInfo, 'Beim Fahrzeug fällt die Bremsflüssigkeit auf: die neue Position kommt in die «Ergänzung 1», die Bremsen bleiben angenommen', async () => {
    await addLabour(page, jobCard(main, BRAKES), FLUID_WORK)
    const addition = jobCard(main, ADDITION)
    await expect(addition.getByRole('row', { name: new RegExp(FLUID_WORK) })).toBeVisible()
    await expect(addition.getByText('Wartet auf Antwort', { exact: true })).toBeVisible()
    // Check 5 (slice 2's 136): what the customer accepted keeps its yes and gains no line.
    const brakes = jobCard(main, BRAKES)
    await expect(brakes.getByText('Angenommen', { exact: true })).toBeVisible()
    await expect(brakes.getByRole('row', { name: new RegExp(FLUID_WORK) })).toHaveCount(0)
    await expect(badges.getByText('Angenommen', { exact: true })).toBeVisible()
    await addition.scrollIntoViewIfNeeded()
  })

  await step(page, testInfo, 'Er ruft Laura Muster an: sie sagt ja zur Ergänzung', async () => {
    await orderHeader(main).button('Antwort erfassen').click()
    const dialog = page.getByRole('dialog', { name: 'Antwort erfassen' })
    await choose(page, dialog.getByLabel('Antwort kam'), 'per Telefon')
    // The brakes keep their yes; the addition waits and says what it costs more than accepted.
    await expect(dialog.getByLabel(`Antwort zu «${BRAKES}»`)).toHaveValue('Angenommen')
    await expect(dialog.getByLabel(`Antwort zu «${ADDITION}»`)).toHaveValue('Wartet auf Antwort')
    await expect(dialog.getByText(/^\+CHF [\d'’]+\.\d{2} · \+CHF [\d'’]+\.\d{2} inkl\. MWST mehr als angenommen$/)).toBeVisible()
    await choose(page, dialog.getByLabel(`Antwort zu «${ADDITION}»`), 'Angenommen')
    await dialog.getByRole('button', { name: 'Speichern' }).click()
    await expect(dialog).toBeHidden()
    const addition = jobCard(main, ADDITION)
    await expect(addition.getByText('Angenommen', { exact: true })).toBeVisible()
    await expect(addition.getByText(new RegExp(`^Angenommen per Telefon · Claude Geschäftsführer · ${WHEN}$`))).toBeVisible()
    await expect(jobCard(main, WIPERS).getByText('Abgelehnt', { exact: true })).toBeVisible()
    await addition.scrollIntoViewIfNeeded()
  })
})

/** The card of one group on «Positionen», found by the title a person reads on it. */
function jobCard(main: Locator, title: string): Locator {
  return main.locator('[data-testid^="job-"]').filter({ has: main.page().getByText(title, { exact: true }) })
}

async function addGroup(page: Page, main: Locator, name: string): Promise<void> {
  // KAN-1277: «Positionen»'s own button, there whether or not the header names the step.
  await main.getByTestId('jobs-add').click()
  const dialog = page.getByRole('dialog', { name: 'Gruppe hinzufügen' })
  await dialog.getByLabel('Bezeichnung').fill(name)
  await dialog.getByRole('button', { name: 'Hinzufügen' }).click()
  await expect(dialog).toBeHidden()
  await expect(main.getByText(name, { exact: true })).toBeVisible()
}

/** Half an hour of «Mechanik» by time, at the rate the screen proposes. */
async function addLabour(page: Page, card: Locator, text: string): Promise<void> {
  await card.getByRole('button', { name: 'Position', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Position hinzufügen' })
  await dialog.getByText('Arbeit', { exact: true }).click()
  await dialog.getByLabel('Bezeichnung').fill(text)
  await choose(page, dialog.getByLabel('Arbeitskategorie'), 'Mechanik')
  await dialog.getByLabel(/^Menge/).fill('0.5')
  await expect(dialog.getByText(/^Vorschlag: /)).toBeVisible()
  await dialog.getByRole('button', { name: 'Speichern' }).click()
  await expect(dialog).toBeHidden()
}

async function choose(page: Page, select: Locator, option: string): Promise<void> {
  await select.click()
  await page.getByRole('option', { name: option, exact: true }).click()
}
