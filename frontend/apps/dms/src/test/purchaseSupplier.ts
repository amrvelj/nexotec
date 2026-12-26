import { expect, vi } from 'vitest'
import { fireEvent, screen } from '@testing-library/react'
import type { ContactRead } from '../api/types'
import i18n from '../i18n'
import type { FakeRoute } from './fakeBackend'
import { contact } from './fixtures'

/** KAN-465: the supplier contact the purchase's tests pick — a private
 * individual holding the supplier role (VAT prefill: not registered). */
export const SUPPLIER: ContactRead = contact({
  id: '01a20000-0000-7000-8000-000000000465',
  contactNumber: 'K-0465',
  firstName: 'Hans',
  lastName: 'Muster',
  roles: ['supplier'],
})

/** The contact search the dialog's picker reads (`GET /contacts?q=…`). */
export function supplierSearchRoute(contacts: ContactRead[] = [SUPPLIER]): FakeRoute {
  return {
    method: 'GET',
    match: /^\/contacts$/,
    handler: () => ({ items: contacts, nextCursor: null, total: contacts.length }),
  }
}

/** Opens «Kontakt suchen», types the name and picks the contact. */
export async function pickSupplier(contact: ContactRead = SUPPLIER): Promise<void> {
  fireEvent.click(screen.getByRole('button', { name: i18n.t('stockDetail.purchase.supplier.search') }))
  const input = await screen.findByRole('textbox', { name: i18n.t('stockDetail.purchase.supplier.search') })
  fireEvent.change(input, { target: { value: contact.lastName ?? contact.contactNumber } })
  fireEvent.click(await screen.findByRole('option', { name: new RegExp(contact.contactNumber) }, { timeout: 3000 }))
}

/** KAN-1265 PR 11 (ruling aa): presses «Konfiguration stimmt» once the configuration is read — a car
 * with a configuration is booked only then. */
export async function confirmConfiguration(): Promise<void> {
  const button = await screen.findByRole('button', { name: i18n.t('stockDetail.purchase.inPlace.configuration.confirm') })
  await vi.waitFor(() => expect(button).toBeEnabled())
  fireEvent.click(button)
}

/** KAN-1265 PR 12b (ruling bb): the take-over km the booking needs, typed into «Technische Angaben»;
 * the keys (2) and the tyres («Sommerreifen montiert») stay at their defaults. What it sends:
 * `TAKE_OVER_SENT`. */
export function fillTakeOver(km = "42'000"): void {
  fireEvent.change(screen.getByTestId('mileage-input'), { target: { value: km } })
}

/** The «Technische Angaben» a booking after `fillTakeOver()` sends. */
export const TAKE_OVER_SENT = { odometerKm: 42_000, keyCount: 2, tyres: 'summer_mounted' } as const
