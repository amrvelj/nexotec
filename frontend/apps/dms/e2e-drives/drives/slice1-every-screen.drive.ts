// KAN-1010 PR-4 (criterion 5): every screen of slice 1 looked at once - a tour, not a working day.
// The slice page lists the screens in section 4 (version 0.9): at the desk D1 to D21, the planner
// PL1 to PL4, the technician's phone P1 and P2, the four administration screens and the sidebar (X7).
// This drive opens each of them once, in German, as the person who uses it - the service advisor
// on a desktop window, the technician on a phone-sized one - and leaves one screenshot per screen in
// the record. The screenshots are what a person looks at; what that look found is in the ticket's
// hand-over, and each defect is a ticket of its own (criterion 5).
//
// Each step's title starts with the screen's name on the slice page («D3 Verrechnung», «PL4», «P2»):
// the slice-1 index (tests/aftersales/test_slice1_acceptance_checks.py, SCREENS) names, per screen,
// the step that shows it, and fails when a screen of section 4 has none.
//
// It checks only that each screen is the one it claims to be (its heading or its dialog's title):
// what a screen must do is proven by the checks' tests and by the working-day drives. It changes
// only records of its own: two cars and two orders under the run's VINs - the first at
// «Rechnungsbereit» with the car still in the house, the second cancelled with its car gone - and
// a dialog it only opens is closed with «Abbrechen». A dialog that would change the seed's set-up
// (a block in the planner, a rate) is opened and closed, never saved.

import type { Locator, Page } from '@playwright/test'
import { expect, nativeFieldParts, signIn, step, test } from '../support/drive'
import { orderHeader } from '../support/orderHeader'
import { runVin } from '../support/records'

// The seed's package (scripts/seed_test_betrieb_setup.py, SERVICE_PACKAGES): one labour position of
// an hour, category «Mechanik», «Prüfung nötig».
const PACKAGE = 'Bremsbeläge vorne ersetzen'
const LABOUR = 'Bremsbeläge und Bremsscheiben vorne ersetzen'

test('Jeder Bildschirm von Slice 1, einmal angesehen: am Schreibtisch und am Telefon', async ({ page, phone }, testInfo) => {
  const now = Date.now()
  const vin = runVin(now)
  const secondVin = runVin(now + 1)
  const main = page.getByRole('main')
  let orderNumber = ''

  await step(page, testInfo, 'X7 Der Serviceberater meldet sich an: «Aufträge» und «Planer» in der Seitenleiste', async () => {
    await signIn(page, 'manager')
    const nav = page.getByRole('navigation')
    await expect(nav.getByText('Aufträge', { exact: true })).toBeVisible()
    await expect(nav.getByText('Planer', { exact: true })).toBeVisible()
  })

  await step(page, testInfo, 'D1 Die Auftragsliste mit ihren Schnellfiltern', async () => {
    await page.getByRole('navigation').getByText('Aufträge', { exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Werkstattaufträge' })).toBeVisible()
    await expect(main.getByText('Heute erwartet', { exact: true }).first()).toBeVisible()
  })

  await step(page, testInfo, 'D2 Neuer Auftrag: Kontakt gewählt, das Fahrzeug mit seiner VIN erfasst', async () => {
    await page.getByRole('button', { name: 'Neuer Auftrag' }).first().click()
    const dialog = page.getByRole('dialog', { name: 'Neuer Auftrag' })
    await dialog.getByLabel('Kontrollschild, Kontakt, VIN, Marke oder Modell').fill('Muster')
    await dialog.getByRole('option', { name: /Laura Muster/ }).click()
    await dialog.getByRole('button', { name: 'Fahrzeug erfassen' }).click()
    const capture = page.getByRole('dialog', { name: 'Neues Fahrzeug' })
    await capture.getByLabel('VIN').fill(vin)
    await capture.getByRole('button', { name: 'Erstellen' }).click()
    await expect(capture).toBeHidden()
    await expect(dialog.getByRole('button', { name: 'Auftrag anlegen' })).toBeEnabled()
  })

  await step(page, testInfo, 'D3 Positionen: der neue Auftrag im Entwurf', async () => {
    await page.getByRole('dialog', { name: 'Neuer Auftrag' }).getByRole('button', { name: 'Auftrag anlegen' }).click()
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
    await expect(main.getByRole('tab', { name: 'Positionen' })).toHaveAttribute('aria-selected', 'true')
  })

  await step(page, testInfo, 'D13 Position: ein Paket aus dem Servicekatalog', async () => {
    await main.getByRole('button', { name: 'Position', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Position hinzufügen' })
    await dialog.getByText('Aus dem Katalog', { exact: true }).click()
    await dialog.getByLabel('Paket').click()
    await page.getByRole('option', { name: PACKAGE }).click()
    await expect(dialog.getByText(`${LABOUR} · 1 h`)).toBeVisible()
  })

  await step(page, testInfo, 'D8 Antwort erfassen', async () => {
    const position = page.getByRole('dialog', { name: 'Position hinzufügen' })
    await position.getByRole('button', { name: 'Speichern' }).click()
    await expect(position).toBeHidden()
    await expect(main.getByRole('row', { name: new RegExp(LABOUR) })).toBeVisible()
    await orderHeader(main).button('Antwort erfassen').click()
    const dialog = page.getByRole('dialog', { name: 'Antwort erfassen' })
    await dialog.getByLabel(`Antwort zu «${PACKAGE}»`).click()
    await page.getByRole('option', { name: 'Angenommen' }).click()
    await expect(dialog.getByRole('button', { name: 'Speichern' })).toBeEnabled()
  })

  await step(page, testInfo, 'D3 Übersicht', async () => {
    const answer = page.getByRole('dialog', { name: 'Antwort erfassen' })
    await answer.getByRole('button', { name: 'Speichern' }).click()
    await expect(answer).toBeHidden()
    await main.getByRole('tab', { name: 'Übersicht' }).click()
    await expect(main.getByRole('tab', { name: 'Übersicht' })).toHaveAttribute('aria-selected', 'true')
  })

  await step(page, testInfo, 'PL3 Die Planung am Auftrag', async () => {
    await main.getByRole('tab', { name: 'Planung' }).click()
    await expect(main.getByRole('tab', { name: 'Planung' })).toHaveAttribute('aria-selected', 'true')
    await expect(main.getByText(PACKAGE, { exact: true }).first()).toBeVisible()
  })

  await step(page, testInfo, 'PL2 Einplanen: die Gruppe im Planer buchen', async () => {
    await main.getByRole('button', { name: 'Einplanen' }).first().click()
    await expect(page.getByRole('dialog', { name: `Einplanen: ${PACKAGE}` })).toBeVisible()
  })

  await step(page, testInfo, 'D14 Fahrzeug ist da', async () => {
    const book = page.getByRole('dialog', { name: `Einplanen: ${PACKAGE}` })
    await book.getByRole('button', { name: 'Abbrechen' }).click()
    await expect(book).toBeHidden()
    await orderHeader(main).button('Fahrzeug ist da').click()
    const arrival = page.getByRole('dialog', { name: 'Fahrzeug ist da' })
    await arrival.getByLabel('Kilometerstand').fill('42180')
    await expect(arrival.getByRole('button', { name: 'Fahrzeug ist da' })).toBeEnabled()
  })

  await step(page, testInfo, 'D3 Annahme', async () => {
    const arrival = page.getByRole('dialog', { name: 'Fahrzeug ist da' })
    await arrival.getByRole('button', { name: 'Fahrzeug ist da' }).click()
    await expect(arrival).toBeHidden()
    await main.getByRole('tab', { name: 'Annahme' }).click()
    await expect(main.getByRole('tab', { name: 'Annahme' })).toHaveAttribute('aria-selected', 'true')
  })

  await step(phone, testInfo, 'P1 Der Techniker am Telefon: sein Start mit den Fahrzeugen im Haus', async () => {
    await signIn(phone, 'technician')
    await expect(phone.getByText('Claude Werkstatt')).toBeVisible()
    await expect(phone.getByLabel('Fahrzeug im Haus suchen')).toBeVisible()
  })

  await step(phone, testInfo, 'P2 Die Gruppe am Telefon, noch nicht begonnen', async () => {
    await phone.getByLabel('Fahrzeug im Haus suchen').fill(orderNumber)
    await phone.getByRole('button', { name: new RegExp(`${orderNumber} ${PACKAGE}`) }).click()
    await expect(phone.getByRole('heading', { name: PACKAGE })).toBeVisible()
    await expect(phone.getByRole('button', { name: 'Start' })).toBeVisible()
  })

  await step(phone, testInfo, 'P2 Die Uhr läuft', async () => {
    await phone.getByRole('button', { name: 'Start' }).click()
    await expect(phone.getByRole('button', { name: /^Stopp · \d{2}:\d{2}$/ })).toBeVisible()
  })

  await step(phone, testInfo, 'P2 Fertig gemeldet', async () => {
    await phone.getByRole('button', { name: 'Fertig' }).click()
    await expect(phone.getByRole('button', { name: 'Wieder öffnen' })).toBeVisible()
  })

  await step(page, testInfo, 'D3 Arbeit & Zeit', async () => {
    // The desk's window shows what it read last; the advisor opens the order afresh.
    await page.reload()
    await main.getByRole('tab', { name: 'Arbeit & Zeit' }).click()
    await expect(main.getByText('Noch keine Qualitätskontrolle.')).toBeVisible()
  })

  await step(page, testInfo, 'D21 Eine Stempelung korrigieren', async () => {
    await main.getByRole('button', { name: 'Korrigieren', exact: true }).first().click()
    const dialog = page.getByRole('dialog', { name: 'Stempelung korrigieren' })
    await expect(dialog).toBeVisible()
    // KAN-1255: the native date and time fields are drawn as in a Swiss German browser - day,
    // month, year, and 24 hours without AM/PM - not «12/20/2026» and «01:50 AM».
    const [year, month, day] = (await dialog.getByLabel('Datum Beginn').inputValue()).split('-').map(Number)
    expect(await nativeFieldParts(page, 'Datum Beginn')).toEqual([day, month, year])
    expect(await nativeFieldParts(page, 'Beginn')).toHaveLength(2)
  })

  await step(page, testInfo, 'D10 Qualitätskontrolle', async () => {
    const correct = page.getByRole('dialog', { name: 'Stempelung korrigieren' })
    await correct.getByRole('button', { name: 'Abbrechen' }).click()
    await expect(correct).toBeHidden()
    // KAN-1272: since KAN-1173 the header's filled button and the «Arbeit & Zeit» tab both read
    // «Qualitätskontrolle»; the step is the order's main action, so the drive presses the header's.
    const mainButton = orderHeader(main).dueStep
    await expect(mainButton).toHaveText('Qualitätskontrolle')
    await mainButton.click()
    await expect(page.getByRole('dialog', { name: 'Qualitätskontrolle' })).toBeVisible()
  })

  await step(page, testInfo, 'D3 Verrechnung', async () => {
    const check = page.getByRole('dialog', { name: 'Qualitätskontrolle' })
    await check.getByRole('button', { name: 'Kontrolle speichern' }).click()
    await expect(check).toBeHidden()
    await main.getByRole('tab', { name: 'Verrechnung' }).click()
    await main.getByLabel('Zeit zum Verrechnen wählen').click()
    await page.getByRole('option', { name: /^Offerierte Zeit/ }).click()
    await main.getByRole('button', { name: 'Übernehmen' }).click()
    await expect(main.getByRole('alert', { name: 'Das verhindert «Rechnungsbereit»' })).toBeHidden()
  })

  await step(page, testInfo, 'D11 «Rechnungsbereit» bestätigen', async () => {
    // KAN-1277: D11 is the tab «Verrechnung», which is open; the header names the step too.
    await main.getByTestId('billing-confirm').click()
    await expect(page.getByRole('dialog', { name: 'Rechnungsbereit bestätigen' })).toBeVisible()
  })

  await step(page, testInfo, 'D12 Fahrzeug übergeben', async () => {
    const confirm = page.getByRole('dialog', { name: 'Rechnungsbereit bestätigen' })
    await confirm.getByRole('button', { name: 'Rechnungsbereit' }).click()
    await expect(confirm).toBeHidden()
    await expect(main.getByRole('alert', { name: 'Rechnungsbereit' })).toBeVisible()
    await moreActions(page).click()
    await page.getByRole('menuitem', { name: 'Fahrzeug übergeben' }).click()
    await expect(page.getByRole('dialog', { name: 'Fahrzeug übergeben' })).toBeVisible()
  })

  await step(page, testInfo, 'D3 Verlauf', async () => {
    const handover = page.getByRole('dialog', { name: 'Fahrzeug übergeben' })
    await handover.getByRole('button', { name: 'Abbrechen' }).click()
    await expect(handover).toBeHidden()
    await main.getByRole('tab', { name: 'Verlauf' }).click()
    await expect(main.getByRole('tab', { name: 'Verlauf' })).toHaveAttribute('aria-selected', 'true')
    // KAN-1252: «Position erledigt» names the position; nobody changed its description.
    const done = main.getByTestId('history-entry').filter({ hasText: 'Position erledigt:' })
    await expect(done.first()).toBeVisible()
    await expect(done.getByText('Bezeichnung', { exact: true })).toHaveCount(0)
  })

  await step(page, testInfo, 'D16 Nicht erschienen und stornieren: das Menü eines zweiten Auftrags', async () => {
    await page.goto('/aftersales')
    await page.getByRole('button', { name: 'Neuer Auftrag' }).first().click()
    const dialog = page.getByRole('dialog', { name: 'Neuer Auftrag' })
    await dialog.getByLabel('Kontrollschild, Kontakt, VIN, Marke oder Modell').fill('Muster')
    await dialog.getByRole('option', { name: /Laura Muster/ }).click()
    await dialog.getByRole('button', { name: 'Fahrzeug erfassen' }).click()
    const capture = page.getByRole('dialog', { name: 'Neues Fahrzeug' })
    await capture.getByLabel('VIN').fill(secondVin)
    await capture.getByRole('button', { name: 'Erstellen' }).click()
    await expect(capture).toBeHidden()
    await dialog.getByRole('button', { name: 'Auftrag anlegen' }).click()
    await expect(dialog).toBeHidden()
    await expect(main.getByText(`${secondVin} · Laura Muster`)).toBeVisible()
    await moreActions(page).click()
    await expect(page.getByRole('menuitem', { name: 'Nicht erschienen' })).toBeVisible()
    await expect(page.getByRole('menuitem', { name: 'Auftrag stornieren' })).toBeVisible()
  })

  await step(page, testInfo, 'PL3 Die Annahme festlegen: gestern früh, mit einem Slot im Planer', async () => {
    await page.keyboard.press('Escape')
    await main.getByRole('tab', { name: 'Planung' }).click()
    await main.getByRole('button', { name: 'Annahme festlegen' }).click()
    const dialog = page.getByRole('dialog', { name: 'Annahme' })
    // Yesterday morning, so the appointment has passed and «Nicht erschienen» may be recorded.
    await dialog.getByLabel('Datum').fill(zurichDate(now - DAY_MS))
    await dialog.getByLabel('Zeit').fill('08:00')
    await dialog.getByLabel('Slot im Planer für').click()
    await page.getByRole('option', { name: 'Hebebühne 1' }).click()
    // The list stays open for a second pick; a person clicks back into the form to close it.
    await dialog.getByLabel('Zeit').click()
    await expect(page.getByRole('option', { name: 'Hebebühne 1' })).toBeHidden()
    await expect(dialog.getByRole('button', { name: 'Speichern', exact: true })).toBeVisible()
  })

  await step(page, testInfo, 'D16 Nicht erschienen?', async () => {
    const dialog = page.getByRole('dialog', { name: 'Annahme' })
    await dialog.getByRole('button', { name: 'Speichern', exact: true }).click()
    // The planner may answer with a warning (a block on «Hebebühne 1» at that hour): the dialog then
    // stays and asks once more, «Trotzdem speichern». Otherwise it closes and the tab shows the slot.
    const anyway = dialog.getByRole('button', { name: 'Trotzdem speichern' })
    const slot = main.getByText('Slot im Planer: Hebebühne 1')
    await expect(anyway.or(slot)).toBeVisible()
    if (await anyway.isVisible()) await anyway.click()
    await expect(dialog).toBeHidden()
    await expect(slot).toBeVisible()
    await moreActions(page).click()
    await page.getByRole('menuitem', { name: 'Nicht erschienen' }).click()
    await expect(page.getByRole('dialog', { name: 'Nicht erschienen?' })).toBeVisible()
  })

  await step(page, testInfo, 'D16 Auftrag stornieren', async () => {
    const noShow = page.getByRole('dialog', { name: 'Nicht erschienen?' })
    await noShow.getByRole('button', { name: 'Abbrechen' }).click()
    await expect(noShow).toBeHidden()
    await moreActions(page).click()
    await page.getByRole('menuitem', { name: 'Fahrzeug ist da' }).click()
    const arrival = page.getByRole('dialog', { name: 'Fahrzeug ist da' })
    await arrival.getByLabel('Kilometerstand').fill('1500')
    await arrival.getByRole('button', { name: 'Fahrzeug ist da' }).click()
    await expect(arrival).toBeHidden()
    await moreActions(page).click()
    await page.getByRole('menuitem', { name: 'Auftrag stornieren' }).click()
    const cancel = page.getByRole('dialog', { name: 'Auftrag stornieren' })
    await cancel.getByLabel('Grund der Stornierung').fill('Kunde hat abgesagt')
    await expect(cancel.getByRole('button', { name: 'Auftrag stornieren' })).toBeEnabled()
  })

  await step(page, testInfo, 'D12 Ein stornierter Auftrag, dessen Fahrzeug noch bei uns steht', async () => {
    const cancel = page.getByRole('dialog', { name: 'Auftrag stornieren' })
    await cancel.getByRole('button', { name: 'Auftrag stornieren' }).click()
    await expect(cancel).toBeHidden()
    await expect(main.getByRole('alert', { name: 'Storniert: Fahrzeug steht noch bei uns' })).toBeVisible()
  })

  await step(page, testInfo, 'D12 «Fahrzeug geht: festhalten»', async () => {
    await main.getByRole('button', { name: 'Fahrzeug geht: festhalten' }).click()
    const leaves = page.getByRole('dialog', { name: 'Fahrzeug geht: festhalten' })
    await leaves.getByLabel('Wer hat das Fahrzeug mitgenommen').fill('Laura Muster')
    await expect(leaves.getByRole('button', { name: 'Speichern' })).toBeEnabled()
  })

  await step(page, testInfo, 'PL1 Der Planer: ein Tag, eine Zeile je Person und Arbeitsplatz', async () => {
    const leaves = page.getByRole('dialog', { name: 'Fahrzeug geht: festhalten' })
    await leaves.getByRole('button', { name: 'Speichern' }).click()
    await expect(leaves).toBeHidden()
    await page.getByRole('navigation').getByText('Planer', { exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Planer' })).toBeVisible()
  })

  await step(page, testInfo, 'PL4 Eine Ressource blockieren', async () => {
    await main.getByRole('button', { name: 'Ressource blockieren' }).click()
    await expect(page.getByRole('dialog', { name: 'Ressource blockieren' })).toBeVisible()
  })

  await step(page, testInfo, 'Verwaltung: Stundenansätze', async () => {
    const block = page.getByRole('dialog', { name: 'Ressource blockieren' })
    await block.getByRole('button', { name: 'Abbrechen' }).click()
    await expect(block).toBeHidden()
    await page.goto('/administration/workshop/labour-rates')
    await expect(main.getByText('Arbeitskategorien', { exact: true }).first()).toBeVisible()
  })

  await step(page, testInfo, 'Verwaltung: Servicekatalog', async () => {
    await page.goto('/administration/workshop/service-catalogue')
    await expect(main.getByText(PACKAGE, { exact: true }).first()).toBeVisible()
  })

  await step(page, testInfo, 'Verwaltung: Planer-Ressourcen', async () => {
    await page.goto('/administration/workshop/planner-resources')
    await expect(main.getByText('Ressourcen', { exact: true }).first()).toBeVisible()
  })

  await step(page, testInfo, 'Verwaltung: Einstellungen des Planers', async () => {
    await page.goto('/administration/settings/planning')
    await expect(main.getByText('Planer', { exact: true }).first()).toBeVisible()
  })

  await step(page, testInfo, 'Verwaltung: Einstellungen des Auftrags', async () => {
    await page.goto('/administration/settings/aftersales')
    await expect(page.getByRole('heading', { name: 'Werkstatt' })).toBeVisible()
  })

  await step(page, testInfo, 'D1 Zurück in der Liste: der erste Auftrag rechnungsbereit, der zweite storniert', async () => {
    await page.goto('/aftersales')
    await expect(page.getByRole('heading', { name: 'Werkstattaufträge' })).toBeVisible()
    await expect(main.getByRole('row', { name: new RegExp(orderNumber) }).getByText('Rechnungsbereit')).toBeVisible()
    await expect(main.getByRole('row', { name: new RegExp(secondVin) }).getByText('Storniert')).toBeVisible()
  })
})

const DAY_MS = 24 * 60 * 60 * 1000

/** A day as the date field takes it (YYYY-MM-DD), in Zurich - the Betrieb's day, not the runner's. */
function zurichDate(ms: number): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Zurich', year: 'numeric', month: '2-digit', day: '2-digit' }).format(ms)
}

/** The overflow of the order's header, which carries the order's row menu (ADR-061). */
function moreActions(page: Page): Locator {
  return page.getByRole('main').getByRole('button', { name: 'Weitere Aktionen' }).first()
}
