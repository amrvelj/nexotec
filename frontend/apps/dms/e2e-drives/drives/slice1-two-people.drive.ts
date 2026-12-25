// KAN-1010 PR-3e: «Zwei Personen» - what slice 1 does when more than one person works on an order,
// on the screens and in German: the technician on his phone and the service advisor, who stamps
// in on the same work; then a colleague at the desk whose role holds no workshop orders.
//
// Who: the test Betrieb's Geschäftsführer, who is also its service advisor, in the desk's window
// (`page`); its technician in a phone-sized window of his own (`phone`); its seller at a desk of
// her own (`colleague`). Each signs in by themselves.
// What it checks (the slice-1 index, tests/aftersales/test_slice1_acceptance_checks.py, names the
// checks it covers):
//   - with a colleague still stamped in on the work, «Fertig» on the phone first asks, naming the
//     colleague; confirmed, it ends both clocks (check 28, the colleague's part);
//   - somebody who stamped in on the order is not its checker without a reason: the dialog says so,
//     saving without a reason is refused with the screen's sentence, and with one the check is shown
//     as «Selbstkontrolle» with its reason (check 33, ruling 227);
//   - a role without workshop orders - the seller - opens «Aufträge» (the entry follows the Betrieb's
//     modules, not her role) and the list shows her no order and no «Neuer Auftrag»; the order's own
//     address shows her nothing of it (check 42, the role's part; the list's sentence is KAN-1238).
// What it does not drive, and leaves to its tests: a second Betrieb. The test Betrieb is one Betrieb
// of its own (KAN-962, ADR-310) and a drive works in it only, so check 42's «a Betrieb without the
// module gets not found» and the tenant's 404 stay in tests/aftersales/test_kan810_service_order.py.
// What it leaves: one car and one order of its own, its work done and checked, the car still in the
// house, until the Betrieb's next reset (KAN-962).

import { expect, signIn, step, test } from '../support/drive'
import { openSection, orderHeader } from '../support/orderHeader'
import { runVin } from '../support/records'

// The seed's package (scripts/seed_test_betrieb_setup.py, SERVICE_PACKAGES): one labour position of
// an hour, category «Mechanik», «Prüfung nötig».
const PACKAGE = 'Bremsbeläge vorne ersetzen'
const LABOUR = 'Bremsbeläge und Bremsscheiben vorne ersetzen'
const SELF_CHECK_REASON = 'Allein in der Werkstatt, Probefahrt gemacht'

test('Zwei Personen: der Techniker und der Serviceberater am selben Auftrag, die Verkäuferin ohne Werkstatt', async ({ page, phone, colleague }, testInfo) => {
  const vin = runVin(Date.now())
  const main = page.getByRole('main')
  // The badges under the order's title: the order's state, then the workshop's.
  const badges = main.getByText(`${vin} · Laura Muster`, { exact: true }).locator('xpath=../following-sibling::div[1]')
  let orderNumber = ''
  let orderPath = ''

  await step(page, testInfo, 'Der Serviceberater meldet sich an und legt für Laura Muster einen Auftrag an', async () => {
    await signIn(page, 'manager')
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
    orderPath = new URL(page.url()).pathname
  })

  await step(page, testInfo, `Er nimmt «${PACKAGE}» aus dem Katalog, Laura Muster sagt ja, das Fahrzeug ist da`, async () => {
    // KAN-1277: a new order's due step is its first group (KAN-950); «Positionen» names it too.
    await expect(orderHeader(main).dueStep).toHaveText('Gruppe hinzufügen')
    await orderHeader(main).dueStep.click()
    const group = page.getByRole('dialog', { name: 'Gruppe hinzufügen' })
    await group.getByLabel('Bezeichnung').fill(PACKAGE)
    await group.getByRole('button', { name: 'Hinzufügen' }).click()
    await expect(group).toBeHidden()
    await main.getByRole('button', { name: 'Position', exact: true }).click()
    const position = page.getByRole('dialog', { name: 'Position hinzufügen' })
    await position.getByText('Aus dem Katalog', { exact: true }).click()
    await position.getByLabel('Paket').click()
    await page.getByRole('option', { name: PACKAGE }).click()
    await position.getByRole('button', { name: 'Speichern' }).click()
    await expect(position).toBeHidden()
    await expect(main.getByRole('row', { name: new RegExp(LABOUR) })).toBeVisible()
    await orderHeader(main).button('Antwort erfassen').click()
    const answer = page.getByRole('dialog', { name: 'Antwort erfassen' })
    await answer.getByLabel(`Antwort zu «${PACKAGE}»`).click()
    await page.getByRole('option', { name: 'Angenommen' }).click()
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

  await step(phone, testInfo, 'Der Techniker meldet sich am Handy an, sucht den Auftrag und stempelt ein', async () => {
    await signIn(phone, 'technician')
    await phone.getByLabel('Fahrzeug im Haus suchen').fill(orderNumber)
    await phone.getByRole('button', { name: new RegExp(`${orderNumber} ${PACKAGE}`) }).click()
    await expect(phone.getByRole('heading', { name: PACKAGE })).toBeVisible()
    await phone.getByRole('button', { name: 'Start' }).click()
    await expect(phone.getByRole('button', { name: /^Stopp · \d{2}:\d{2}$/ })).toBeVisible()
  })

  await step(page, testInfo, 'Der Serviceberater hilft mit: er öffnet dieselbe Arbeit in der Werkstatt und stempelt auch ein', async () => {
    await page.goto('/workshop')
    await expect(page.getByRole('heading', { name: 'Meine Arbeiten' })).toBeVisible()
    await page.getByLabel('Fahrzeug im Haus suchen').fill(orderNumber)
    await page.getByRole('button', { name: new RegExp(`${orderNumber} ${PACKAGE}`) }).click()
    await expect(page.getByRole('heading', { name: PACKAGE })).toBeVisible()
    await page.getByRole('button', { name: 'Start' }).click()
    await expect(page.getByRole('button', { name: /^Stopp · \d{2}:\d{2}$/ })).toBeVisible()
  })

  await step(phone, testInfo, 'Der Techniker meldet die Arbeit fertig: das Handy fragt zuerst und nennt den Kollegen, der noch stempelt', async () => {
    // His window still shows the job as he opened it, before the colleague stamped in: the server
    // names the colleague in its answer to «Fertig», not what the phone read.
    await phone.getByRole('button', { name: 'Fertig' }).click()
    const asked = phone.getByRole('dialog', { name: 'Noch eingestempelt' })
    await expect(asked.getByText('Noch eingestempelt: Claude Geschäftsführer. Trotzdem als fertig melden? Die Uhr wird dabei gestoppt.')).toBeVisible()
    // Asked, nothing is done yet.
    await expect(phone.getByText(/^Erledigt von /)).toHaveCount(0)
  })

  await step(phone, testInfo, 'Er bestätigt: die Arbeit ist erledigt, und keine Uhr läuft mehr', async () => {
    const asked = phone.getByRole('dialog', { name: 'Noch eingestempelt' })
    await asked.getByRole('button', { name: 'Trotzdem fertig melden' }).click()
    await expect(asked).toBeHidden()
    await expect(phone.getByText(/^Erledigt von Claude Werkstatt um \d{2}:\d{2}$/)).toBeVisible()
    await expect(phone.getByText(/läuft/)).toHaveCount(0)
  })

  await step(page, testInfo, 'Beim Serviceberater läuft keine Uhr mehr: die Arbeit ist erledigt', async () => {
    await page.reload()
    await expect(page.getByRole('heading', { name: PACKAGE })).toBeVisible()
    await expect(page.getByText(/^Erledigt von Claude Werkstatt um \d{2}:\d{2}$/)).toBeVisible()
    await expect(page.getByText(/läuft/)).toHaveCount(0)
    await expect(page.getByRole('button', { name: /^Stopp/ })).toHaveCount(0)
  })

  await step(page, testInfo, 'Am Schalter: beide Uhren haben ein Ende; er will kontrollieren, hat aber selbst daran gearbeitet, das sagt der Dialog', async () => {
    await page.goto(orderPath)
    await expect(badges.getByText('Arbeit erledigt', { exact: true })).toBeVisible()
    await openSection(main, 'Arbeit & Zeit')
    await expect(main.getByText(/^Erledigt: Claude Werkstatt, \d{2}\.\d{2}\.\d{4} \d{2}:\d{2}$/)).toBeVisible()
    // Check 28: both clocks on the work have their end, the technician's and his own.
    await expect(main.getByText(/^Claude Werkstatt · \d{2}\.\d{2}\.\d{4} \d{2}:\d{2}–\d{2}:\d{2} · \d+ min$/)).toBeVisible()
    await expect(main.getByText(/^Claude Geschäftsführer · \d{2}\.\d{2}\.\d{4} \d{2}:\d{2}–\d{2}:\d{2} · \d+ min$/)).toBeVisible()
    // KAN-1272: the step is about the section «Arbeit & Zeit», so the drive presses the section's
    // own «Qualitätskontrolle» (the header's filled button has the same name since KAN-1173).
    await main.getByTestId('quality-check-open').click()
    const dialog = page.getByRole('dialog', { name: 'Qualitätskontrolle' })
    await expect(dialog.getByText('Sie haben an diesem Auftrag gearbeitet. Mit einem Grund kontrollieren Sie ihn selbst; die Kontrolle wird als «Selbstkontrolle» angezeigt, mit Grund, Name und Zeit.')).toBeVisible()
  })

  await step(page, testInfo, 'Ohne Grund wird die Kontrolle nicht gespeichert', async () => {
    const dialog = page.getByRole('dialog', { name: 'Qualitätskontrolle' })
    await dialog.getByRole('button', { name: 'Kontrolle speichern' }).click()
    await expect(dialog.getByText('Sie haben an diesem Auftrag gearbeitet: Sagen Sie, warum Sie ihn selbst kontrollieren.')).toBeVisible()
    await expect(dialog).toBeVisible()
    await expect(main.getByText('Noch keine Qualitätskontrolle.')).toBeVisible()
  })

  await step(page, testInfo, 'Mit dem Grund ist sie gespeichert und als «Selbstkontrolle» gezeigt', async () => {
    const dialog = page.getByRole('dialog', { name: 'Qualitätskontrolle' })
    await dialog.getByLabel('Grund der Selbstkontrolle').fill(SELF_CHECK_REASON)
    await dialog.getByRole('button', { name: 'Kontrolle speichern' }).click()
    await expect(dialog).toBeHidden()
    await expect(badges.getByText('Kontrolliert', { exact: true })).toBeVisible()
    const work = await openSection(main, 'Arbeit & Zeit')
    await expect(work.getByText('Bestanden', { exact: true })).toBeVisible()
    await expect(work.getByText('Selbstkontrolle', { exact: true })).toBeVisible()
    await expect(work.getByText(SELF_CHECK_REASON, { exact: true })).toBeVisible()
    await expect(work.getByText('Claude Geschäftsführer', { exact: true })).toBeVisible()
  })

  await step(colleague, testInfo, 'Die Verkäuferin meldet sich an und öffnet «Aufträge»: sie sieht keinen Auftrag und kann keinen anlegen', async () => {
    await signIn(colleague, 'seller')
    // The entry is shown by the Betrieb's modules, not by her role (navEntitlements.ts: hiding is
    // presentation, never a permission); the list's API refuses her role (check 42), and the list
    // says that her role has no access, not that a load failed (KAN-1238).
    await colleague.getByRole('navigation').getByText('Aufträge').click()
    await expect(colleague.getByRole('heading', { name: 'Werkstattaufträge' })).toBeVisible()
    await expect(colleague.getByText('Ihre Rolle hat keinen Zugriff auf Werkstattaufträge.')).toBeVisible()
    await expect(colleague.getByText('Die Aufträge konnten nicht geladen werden.')).toHaveCount(0)
    await expect(colleague.getByText(orderNumber)).toHaveCount(0)
    await expect(colleague.getByText(/^SA-\d{4}-\d{5}$/)).toHaveCount(0)
    await expect(colleague.getByRole('button', { name: 'Neuer Auftrag' })).toHaveCount(0)
  })

  await step(colleague, testInfo, 'Öffnet sie die Adresse des Auftrags, sagt der Bildschirm, dass ihre Rolle das nicht erlaubt, und zeigt nichts davon', async () => {
    await colleague.goto(orderPath)
    // The answer has arrived before the absences are read (the page shows a loader until then).
    // KAN-1238: the title reads as the list's sentence; the reason stays below.
    await expect(colleague.getByText('Ihre Rolle hat keinen Zugriff auf Werkstattaufträge.')).toBeVisible()
    await expect(colleague.getByText('Ihre Rolle erlaubt diese Aktion nicht.')).toBeVisible()
    // KAN-1251: the breadcrumb names «Auftrag», never the order's id.
    const orderId = orderPath.split('/').at(-1) ?? ''
    await expect(colleague.locator('[data-breadcrumb-segment] [aria-current="page"]')).toHaveText('Auftrag')
    await expect(colleague.getByText(orderId)).toHaveCount(0)
    await expect(colleague.getByText(orderNumber)).toHaveCount(0)
    await expect(colleague.getByText(`${vin} · Laura Muster`)).toHaveCount(0)
    await expect(colleague.getByText(LABOUR)).toHaveCount(0)
  })
})
