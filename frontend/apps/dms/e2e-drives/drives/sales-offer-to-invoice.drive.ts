// The sale of the staging test (KAN-962's unattended run does it through the API,
// scripts/staging_test_betrieb_run.py `sale`), here on the screens: the seller makes the contract from
// Laura Muster's open offer and confirms it; the Geschäftsführer delivers the pending events, so
// Sales learns that the car was bought into stock; the seller asks for the invoice.
//
// Who: the test Betrieb's seller in the desk's window (`page`); its Geschäftsführer at a desk of
// their own (`colleague`), signed in there.
// What it starts from: the seed's sample offer (scripts/seed_test_betrieb_samples.py), the only open
// offer of Laura Muster. A sale needs a car bought into stock, and each run would use up one, so the
// drive does not make its own: it runs once per reset of the test Betrieb (KAN-962), and says so when
// the offer is gone.
// What it leaves: the contract, confirmed, its invoice asked for (the header says when and by whom); the
// stock car reserved for it.
//
// On a local server the deployment notice with «Ereignisse zustellen» shows only when the dev server
// is started with VITE_OUTBOX_WORKER_ABSENT=true, as staging's build is (README).

import { expect, signIn, step, test } from '../support/drive'

test('Ein Verkauf: aus der Offerte wird ein Vertrag, und die Rechnung wird angefordert', async ({ page, colleague }, testInfo) => {
  const main = page.getByRole('main')
  let offerNumber = ''
  let stockNumber = ''
  let price = ''
  // The record's header: the title, the contract's key «C-000002 ← O-000001» and the badges under
  // it (its kind and its state), and the main button.
  const header = main.locator('[data-record-header]')
  const contractKey = () => header.getByText(new RegExp(`^C-\\d{6} ← ${offerNumber}$`))

  await step(page, testInfo, 'Der Verkaufsberater meldet sich an', async () => {
    await signIn(page, 'seller')
  })

  await step(page, testInfo, 'Er öffnet die offene Offerte von Laura Muster', async () => {
    await page.getByRole('navigation').getByRole('link', { name: 'Verkauf' }).click()
    await expect(main.getByRole('heading', { name: 'Offerten & Verträge' })).toBeVisible()
    const open = main.getByRole('row').filter({ hasText: 'Laura Muster' }).filter({ hasText: 'Offerte' }).filter({ hasText: 'Offen' })
    await expect(open, 'Laura Muster hat keine offene Offerte mehr: der Testbetrieb wartet auf seinen Reset (KAN-962).').toHaveCount(1)
    offerNumber = ((await open.getByRole('cell', { name: /^O-\d{6}$/ }).textContent()) ?? '').trim()
    // The offer's price, as the list shows it in its column «Verkaufspreis».
    const columns = await main.getByRole('columnheader').allTextContents()
    const priceColumn = columns.findIndex((name) => name.trim() === 'Verkaufspreis')
    expect(priceColumn, 'Die Liste zeigt keine Spalte «Verkaufspreis».').toBeGreaterThanOrEqual(0)
    price = ((await open.getByRole('cell').nth(priceColumn).textContent()) ?? '').trim()
    expect(price).toMatch(/^CHF [\d']+\.\d{2}$/)
    await open.getByRole('cell', { name: offerNumber, exact: true }).click()
    await expect(main.getByText(offerNumber, { exact: true })).toBeVisible()
    const stock = main.getByRole('button', { name: /^Lagernummer S-\d{6}$/ })
    stockNumber = ((await stock.textContent()) ?? '').replace('Lagernummer', '').trim()
  })

  await step(page, testInfo, 'Er erstellt den Vertrag: Kontakt, Fahrzeug und Preis kommen aus der Offerte', async () => {
    await main.getByRole('button', { name: 'Vertrag erstellen' }).click()
    await expect(contractKey()).toBeVisible()
    await expect(header.getByText('Vertrag', { exact: true })).toBeVisible()
    await expect(header.getByText('Offen', { exact: true })).toBeVisible()
    await expect(main.getByRole('heading', { name: 'Vertrag vervollständigen' })).toBeVisible()
    await expect(main.getByRole('button', { name: 'Laura Muster' })).toBeVisible()
    await expect(main.getByRole('button', { name: `Lagernummer ${stockNumber}` })).toBeVisible()
    // The offer's price is the contract's: on the card «Verkaufspreis» (it shows «—» for a contract
    // without one) and on the line «Verkaufspreis» of the form below it.
    const priceLines = main.getByText('Verkaufspreis', { exact: true }).locator('xpath=..')
    await expect(priceLines.first()).toBeVisible()
    for (const line of await priceLines.all()) await expect(line).toHaveText(`Verkaufspreis${price}`)
  })

  // KAN-1563: «Vertrag bestätigen» asks once, in a dialog that says the contract counts as signed
  // today; the delivery day in it is optional and left empty here. KAN-1607: the drive presses its
  // «Bestätigen».
  await step(page, testInfo, 'Er bestätigt den Vertrag: unterzeichnet heute, eingefroren, Version 1 ist festgehalten', async () => {
    await main.getByRole('button', { name: 'Vertrag bestätigen' }).click()
    const dialog = page.getByRole('dialog', { name: 'Vertrag bestätigen?' })
    const signedOn = dialog.getByText(/^Unterzeichnet am: heute, \d{2}\.\d{2}\.\d{4}$/)
    await expect(signedOn).toBeVisible()
    const signedDay = ((await signedOn.textContent()) ?? '').replace('Unterzeichnet am: heute,', '').trim()
    await dialog.getByRole('button', { name: 'Bestätigen', exact: true }).click()
    await expect(dialog).toBeHidden()
    await expect(header.getByText('Bestätigt', { exact: true })).toBeVisible()
    await expect(main.getByText(`Unterzeichnet am ${signedDay}`, { exact: true })).toBeVisible()
    await expect(main.getByRole('heading', { name: 'Vertrag vervollständigen' })).toHaveCount(0)
    // KAN-955: version 1 is the document written with the contract; the signature is the next one.
    await expect(main.getByRole('row', { name: /^Version 1/ })).toBeVisible()
    await expect(main.getByRole('row', { name: /^Version 2 · unterzeichnet/ })).toBeVisible()
  })

  await step(colleague, testInfo, 'Der Geschäftsführer meldet sich an und stellt die anstehenden Ereignisse zu', async () => {
    await signIn(colleague, 'manager')
    const notice = colleague.getByRole('status').filter({ hasText: 'Diese Umgebung betreibt keinen Hintergrund-Worker' })
    await expect(notice, 'Kein Hinweis «Ereignisse zustellen»: läuft die Umgebung ohne Hintergrund-Worker (README)?').toBeVisible()
    // Every Betrieb's events are delivered (KAN-952); «weitere stehen an» asks to deliver again.
    // A click clears the last answer at once (OutboxDrainAction), so the answer awaited is this
    // round's own.
    let morePending = true
    for (let round = 0; round < 5 && morePending; round += 1) {
      await notice.getByRole('button', { name: 'Ereignisse zustellen' }).click()
      const answer = notice.getByRole('status').filter({ hasText: /^Zugestellt: \d+ · erneut versuchen: \d+ · abgelegt: \d+/ })
      await expect(answer).toBeVisible()
      morePending = /weitere stehen an/.test((await answer.textContent()) ?? '')
    }
    expect(morePending, 'Nach fünf Zustellungen stehen noch Ereignisse an.').toBe(false)
  })

  await step(page, testInfo, 'Der Verkaufsberater fordert die Rechnung an, ohne Kontrollschild', async () => {
    await page.reload()
    const request = main.getByRole('button', { name: 'Rechnung anfordern' })
    await expect(request).toBeEnabled()
    await request.click()
    const dialog = page.getByRole('dialog', { name: 'Rechnung anfordern' })
    await dialog.getByText('Ohne Kontrollschild', { exact: true }).click()
    await dialog.getByRole('button', { name: 'Rechnung anfordern' }).click()
    await expect(dialog).toBeHidden()
    await expect(main.getByRole('alert').filter({ hasText: 'Die Rechnung ist angefordert.' })).toBeVisible()
  })

  await step(page, testInfo, 'Ein zweites Mal geht nicht: die Rechnung ist schon angefordert', async () => {
    const request = main.getByRole('button', { name: 'Rechnung anfordern' })
    await expect(request).toBeDisabled()
    await request.hover({ force: true })
    await expect(page.getByRole('tooltip')).toHaveText(/^Die Rechnung wurde bereits am \d{2}\.\d{2}\.\d{4} angefordert\.$/)
  })

  // KAN-1176: where the contract's state is shown, after a reload too — not only in the tooltip.
  await step(page, testInfo, 'Nach dem Neuladen sagt der Kopf, wann und von wem die Rechnung angefordert ist', async () => {
    await page.reload()
    await expect(contractKey()).toBeVisible()
    await expect(header.getByText(/^Rechnung angefordert am \d{2}\.\d{2}\.\d{4} von \S.+$/)).toBeVisible()
  })
})
