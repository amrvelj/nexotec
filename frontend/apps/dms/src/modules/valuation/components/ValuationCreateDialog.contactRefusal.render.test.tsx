// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status } from '../../../test/fakeBackend'
import { ValuationCreateDialog } from './ValuationCreateDialog'
import type { ValuationRead } from '../../../api/types'

// KAN-1557: `POST /v1/valuations` refuses a do-not-contact or merged contact as «Kontakt zuordnen»
// does. The dialog says the refusal at the contact, in the words «Kontakt zuordnen» uses, and keeps
// what was typed; removing the contact takes the refusal away.

const SUPERSEDED = {
  id: 'val-0',
  valuationNumber: 'BW-2026-0007',
  vehicleVin: 'WVWZZZ1KZAW574099',
  vehicleMake: 'VW',
  vehicleModel: 'Golf',
  vehicleTrim: null,
  vehiclePlate: null,
  vehicleFirstRegistration: '2021-04-01',
  mileage: 80000,
  contactId: 'contact-1',
  contactLabel: 'Didier Perrin',
} as unknown as ValuationRead

function install(reason: string, details: Record<string, unknown>) {
  return installFakeBackend([
    { method: 'GET', match: /^\/integrations\/capabilities\/valuation$/, handler: () => ({ capabilityCode: 'valuation', granted: false }) },
    {
      method: 'POST',
      match: /^\/valuations$/,
      handler: () => status(409, { error: { code: 'conflict', message: 'Refused.', details: { reason, ...details } } }),
    },
  ])
}

async function submit(user: ReturnType<typeof userEvent.setup>) {
  const dialog = await screen.findByRole('dialog')
  await user.type(within(dialog).getByLabelText(i18n.t('valuationCreate.finalOffer'), { exact: false }), '12000')
  await user.click(within(dialog).getByRole('button', { name: i18n.t('valuationCreate.submit') }))
  return dialog
}

afterEach(() => cleanup())

describe('ValuationCreateDialog — a refused contact is said at the contact (KAN-1557)', () => {
  it('says do-not-contact at the contact in the words «Kontakt zuordnen» uses', async () => {
    const user = userEvent.setup()
    install('contact_do_not_contact', { contactNumber: 'K-000042' })
    renderWithProviders(<ValuationCreateDialog opened onClose={() => {}} onCreated={() => {}} supersedes={SUPERSEDED} />)

    const dialog = await submit(user)

    const said = await within(dialog).findByTestId('valuation-create-contact-error')
    expect(said.textContent).toBe(i18n.t('apiRefusal.reasons.contact_do_not_contact', { contactNumber: 'K-000042' }))
    expect(within(dialog).queryByText(i18n.t('valuationCreate.error'))).toBeNull()
    expect(screen.getByRole('dialog')).toBeTruthy()

    await user.click(within(dialog).getByRole('button', { name: i18n.t('common.remove') }))
    expect(within(dialog).queryByTestId('valuation-create-contact-error')).toBeNull()
  })

  it('says a merged contact at the contact', async () => {
    const user = userEvent.setup()
    install('contact_merged', { mergedIntoContactId: 'contact-2' })
    renderWithProviders(<ValuationCreateDialog opened onClose={() => {}} onCreated={() => {}} supersedes={SUPERSEDED} />)

    const dialog = await submit(user)

    const said = await within(dialog).findByTestId('valuation-create-contact-error')
    expect(said.textContent).toBe(i18n.t('apiRefusal.reasons.contact_merged'))
  })
})
