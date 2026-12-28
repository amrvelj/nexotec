// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../i18n'
import type { PublishingProfileRead } from '../../api/types'
import { SecuritySection } from '../../modules/admin/components/business/SecuritySection'
import { FinancingSection } from '../../modules/admin/components/publishing/ProfileSections'
import { RecordCostDialog } from '../../modules/stock/components/stock-detail/RecordCostDialog'
import { installFakeBackend } from '../fakeBackend'
import { keyByKey } from '../keyByKey'
import { renderWithProviders } from '../renderWithProviders'

// KAN-1714: 0.5 months, 5 minutes and a negative price became 1, 15 and 0 as the field was left, without
// a word. The figure stays, the field names its bounds in the user's language, and nothing is sent.
// Hardcoded sentences, not i18n.t(): a key missing from both sides must fail here.

afterEach(async () => {
  await i18n.changeLanguage('de')
})

const refusedWith = (field: HTMLElement) => within(field.closest('.mantine-InputWrapper-root') as HTMLElement).queryByRole('alert')?.textContent ?? null

const LANGUAGES = [
  ['de', 'Muss zwischen 15 und 120 Minuten liegen', 'Muss zwischen 1 und 120 liegen', 'Darf nicht tiefer als CHF 0.00 sein'],
  ['fr', 'Doit être compris entre 15 et 120 minutes', 'Doit être compris entre 1 et 120', 'Ne peut pas être inférieur à CHF 0.00'],
  ['it', 'Deve essere compreso tra 15 e 120 minuti', 'Deve essere compreso tra 1 e 120', 'Non può essere inferiore a CHF 0.00'],
  ['en', 'Must be between 15 and 120 minutes', 'Must be between 1 and 120', 'Must not be below CHF 0.00'],
] as const

describe.each(LANGUAGES)('a figure outside its bounds, in %s (KAN-1714)', (language, minutesSentence, monthsSentence, amountSentence) => {
  it('5 minutes of inactivity stay 5 and are not saved', async () => {
    await i18n.changeLanguage(language)
    const config = {
      authMethod: 'local', mfaEnforced: true, sessionIdleMinutes: null, sessionAbsoluteHours: null, version: 1,
      sessionBounds: { idleMinutesMin: 15, idleMinutesMax: 120, absoluteHoursMin: 1, absoluteHoursMax: 12, platformIdleMinutes: 120 },
    }
    const backend = installFakeBackend([{ method: 'GET', match: /\/dealerships\/dealership-1\/auth-config$/, handler: () => config }])
    renderWithProviders(<SecuritySection dealershipId="dealership-1" />)
    const user = userEvent.setup()
    const label = i18n.t('business.security.idleMinutes')
    const field = await screen.findByRole('textbox', { name: (name) => name.startsWith(label) })
    await keyByKey(user, field, '5')
    expect(refusedWith(field)).toBeNull()
    await user.tab()
    expect(refusedWith(field)).toBe(minutesSentence)
    expect(field).toHaveValue(`5 ${i18n.t('business.security.minutes')}`)
    await user.click(screen.getByRole('button', { name: i18n.t('common.save') }))
    expect(backend.callsTo(/\/auth-config$/, 'PUT')).toHaveLength(0)
  })

  it('half a month and a negative down payment stay as typed and are not saved', async () => {
    await i18n.changeLanguage(language)
    const backend = installFakeBackend([])
    const profile = { dealershipId: 'dealership-1', version: 4, locationOverrides: [] } as unknown as PublishingProfileRead
    renderWithProviders(<FinancingSection profile={profile} target="betrieb" canWrite onWritten={vi.fn()} />)
    const user = userEvent.setup()
    const term = await screen.findByRole('textbox', { name: i18n.t('publishing.fields.financingTermMonths') })
    const downPayment = screen.getByRole('textbox', { name: i18n.t('publishing.fields.financingDownPaymentChf') })
    await keyByKey(user, term, '0.5')
    await keyByKey(user, downPayment, '-500')
    await user.tab()
    expect(term).toHaveValue('0.5')
    expect(refusedWith(term)).toBe(monthsSentence)
    expect(downPayment).toHaveValue('-CHF 500.00')
    expect(refusedWith(downPayment)).toBe(amountSentence)
    await user.click(screen.getByRole('button', { name: i18n.t('common.save') }))
    expect(term).toHaveFocus()
    expect(backend.calls.filter((call) => call.method !== 'GET')).toHaveLength(0)
  })
})

describe('«0.» (KAN-1714)', () => {
  it('reads 0 in a dialog’s amount', async () => {
    installFakeBackend([])
    renderWithProviders(<RecordCostDialog opened onClose={() => {}} onSubmit={async () => {}} />)
    const user = userEvent.setup()
    const amount = await screen.findByRole('textbox', { name: i18n.t('stockDetail.wagenbuch.fields.amount') })
    await keyByKey(user, amount, '0.')
    await user.tab()
    await waitFor(() => expect(amount).toHaveValue('CHF 0.00'))
  })
})
