// KAN-1010 PR-1: the first recorded test drive - slice 1's morning at the desk, from the order
// list to the car standing in the house. The answer, the technician's phone and «Rechnungsbereit»
// are slice1-workshop-day's (PR-3a); the appointment that becomes the order and the handover are
// later drives of PR-3.
//
// Who: the test Betrieb's Geschäftsführer, who is also its service advisor (KAN-962).
// What it checks, on the screen and in German:
//   - a new order for a customer's car found by her name (slice 1, the order on the car);
//   - a car the customer brings for the first time is entered by its VIN in the same dialog;
//   - «Fahrzeug ist da» refuses «-5» with the screen's own sentence (check 22, KAN-950) and takes
//     a whole number of kilometres; the order then says the car is here.

import { expect, signIn, step, test } from '../support/drive'
import { openSection, orderHeader } from '../support/orderHeader'
import { runVin } from '../support/records'

test('Ein Auftrag entsteht, und das Fahrzeug ist da', async ({ page }, testInfo) => {
  const vin = runVin(Date.now())

  await step(page, testInfo, 'Der Serviceberater meldet sich an', async () => {
    await signIn(page, 'manager')
  })

  await step(page, testInfo, 'Er öffnet die Werkstattaufträge', async () => {
    await page.getByRole('navigation').getByText('Aufträge').click()
    await expect(page.getByRole('heading', { name: 'Werkstattaufträge' })).toBeVisible()
  })

  const dialog = page.getByRole('dialog', { name: 'Neuer Auftrag' })

  await step(page, testInfo, 'Er sucht Laura Muster, die Auftraggeberin', async () => {
    await page.getByRole('button', { name: 'Neuer Auftrag' }).first().click()
    await dialog.getByLabel('Kontrollschild, Kontakt, VIN, Marke oder Modell').fill('Muster')
    await dialog.getByRole('option', { name: /Laura Muster/ }).click()
    await expect(dialog.getByText('Fahrzeuge von Laura Muster')).toBeVisible()
  })

  await step(page, testInfo, 'Sie bringt ein Fahrzeug zum ersten Mal: er erfasst es mit der VIN', async () => {
    await dialog.getByRole('button', { name: 'Fahrzeug erfassen' }).click()
    const capture = page.getByRole('dialog', { name: 'Neues Fahrzeug' })
    await capture.getByLabel('VIN').fill(vin)
    await capture.getByRole('button', { name: 'Erstellen' }).click()
    await expect(capture).toBeHidden()
    await expect(dialog.getByText(vin)).toBeVisible()
    // The customer the car was found by orders it and gets the bill. Each party is read in its own
    // line: her name also stands in the line of her workshop orders (KAN-1668).
    await expect(dialog.getByText('Auftraggeber')).toBeVisible()
    await expect(dialog.getByTestId('head-contact')).toHaveText('Laura Muster')
    await expect(dialog.getByTestId('head-invoiceRecipient')).toHaveText('Laura Muster')
  })

  await step(page, testInfo, 'Er legt den Auftrag an', async () => {
    await dialog.getByRole('button', { name: 'Auftrag anlegen' }).click()
    await expect(dialog).toBeHidden()
    const main = page.getByRole('main')
    await expect(main.getByText(`${vin} · Laura Muster`)).toBeVisible()
    await expect(main.getByText(/^SA-\d{4}-\d{5}$/)).toBeVisible()
    await expect(main.getByText('Entwurf', { exact: true })).toBeVisible()
  })

  const arrival = page.getByRole('dialog', { name: 'Fahrzeug ist da' })

  await step(page, testInfo, 'Das Fahrzeug kommt: «-5» Kilometer werden nicht angenommen', async () => {
    await orderHeader(page.getByRole('main')).button('Fahrzeug ist da').click()
    await arrival.getByLabel('Kilometerstand').fill('-5')
    await arrival.getByRole('button', { name: 'Fahrzeug ist da' }).click()
    await expect(arrival.getByText('Nur ganze Kilometer ab 0')).toBeVisible()
    await expect(arrival).toBeVisible()
  })

  await step(page, testInfo, 'Mit 42180 km und dem Parkplatz ist das Fahrzeug da', async () => {
    await arrival.getByLabel('Kilometerstand').fill('42180')
    await arrival.getByLabel('Parkplatz').fill('P7')
    await arrival.getByRole('button', { name: 'Fahrzeug ist da' }).click()
    await expect(arrival).toBeHidden()
    // The order's header now carries the state «Fahrzeug ist da», and the action is spent.
    const main = page.getByRole('main')
    await expect(orderHeader(main).badge('Fahrzeug ist da')).toBeVisible()
    await expect(orderHeader(main).button('Fahrzeug ist da')).toHaveCount(0)
  })

  await step(page, testInfo, 'Die Annahme zeigt den Kilometerstand und den Parkplatz', async () => {
    const main = page.getByRole('main')
    const reception = await openSection(main, 'Annahme')
    await expect(reception.getByText(/^42['’]180 km$/)).toBeVisible()
    await expect(reception.getByText('P7', { exact: true })).toBeVisible()
  })
})
