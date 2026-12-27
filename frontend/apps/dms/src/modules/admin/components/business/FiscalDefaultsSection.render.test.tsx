// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { DealershipRead, DealershipSettingsRead } from '../../../../api/types'
import i18n from '../../../../i18n'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { beginningsLost, keyByKey } from '../../../../test/keyByKey'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { FiscalDefaultsSection } from './FiscalDefaultsSection'

// KAN-1652 — «Zahlungsfrist» and «MWST-Satz» keep what is typed; a lone «-» or «.» and a fraction of
// a day are refused at the field and send nothing (they went out as «no figure» and as 5 for «0.5»).
// KAN-1713 — an emptied «Zahlungsfrist» is refused too (it was saved as 0, payable at once); a typed 0
// is 0.

const DEALERSHIP = { id: 'dealership-1', vatRate: '8.10', version: 3 } as unknown as DealershipRead
const SETTINGS = {
  dealershipId: 'dealership-1',
  currency: 'CHF',
  cashRounding: '0.05',
  defaultPaymentTermsDays: 30,
  fiscalYearStart: '01-01',
  accountingSystem: null,
  mandant: null,
  chartOfAccountsVariant: 'kmu',
  periodLockPolicy: 'month_end_close',
  version: 1,
} as unknown as DealershipSettingsRead
const PATCHED = /\/dealerships\/dealership-1(\/settings)?$/

const t = (key: string) => i18n.t(key)
const missing = () => screen.queryByText(t('business.fiscal.paymentTermsMissing'))
const field = (key: 'paymentTerms' | 'vatRate') =>
  screen.getByRole('textbox', { name: (name) => name.startsWith(t(`business.fiscal.${key}`)) })

function render() {
  const backend = installFakeBackend([
    { method: 'PATCH', match: PATCHED, handler: (req) => ({ ...SETTINGS, ...(req.body as object), version: 2 }) },
  ])
  renderWithProviders(<FiscalDefaultsSection dealership={DEALERSHIP} settings={SETTINGS} />)
  return { backend, user: userEvent.setup(), save: () => screen.getByRole('button', { name: t('common.save') }) }
}

describe('FiscalDefaultsSection — number fields (KAN-1652)', () => {
  it('«Zahlungsfrist» takes whole days: a fraction and a lone «-» are said and not sent', async () => {
    const { backend, user, save } = render()
    const days = field('paymentTerms')
    expect(await beginningsLost(user, days, { suffix: ` ${t('business.fiscal.days')}` })).toEqual([])
    await user.click(save())
    expect(await screen.findByText(t('common.notYetANumber'))).toBeInTheDocument()
    await keyByKey(user, days, '0.5')
    await user.click(save())
    expect(await screen.findByText(t('common.wholeNumber'))).toBeInTheDocument()
    expect(backend.callsTo(PATCHED, 'PATCH')).toHaveLength(0)

    await keyByKey(user, days, '45')
    await user.click(save())
    await waitFor(() => expect(backend.callsTo(PATCHED, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(PATCHED, 'PATCH')[0].body).toEqual({ defaultPaymentTermsDays: 45 })
  })

  it('«MWST-Satz» keeps what is typed; a lone «-» does not clear the rate', async () => {
    const { backend, user, save } = render()
    const rate = field('vatRate')
    expect(await beginningsLost(user, rate, { suffix: ' %' })).toEqual([])
    await user.click(save())
    expect(await screen.findByText(t('common.notYetANumber'))).toBeInTheDocument()
    expect(backend.callsTo(PATCHED, 'PATCH')).toHaveLength(0)
  })
})

describe('FiscalDefaultsSection — «Zahlungsfrist» must have a figure (KAN-1713)', () => {
  it('emptied, it is refused beside the field and nothing is sent, not even another change', async () => {
    const { backend, user, save } = render()
    const days = field('paymentTerms')
    await user.clear(days)
    expect(missing()).not.toBeInTheDocument()
    await user.click(save())
    expect(await screen.findByText(t('business.fiscal.paymentTermsMissing'))).toBeInTheDocument()
    expect(days).toBeInvalid()
    expect(days).toHaveValue('')

    await user.type(screen.getByRole('textbox', { name: t('business.fiscal.mandant') }), '100')
    await user.click(save())
    expect(backend.callsTo(PATCHED, 'PATCH')).toHaveLength(0)

    await user.type(days, '45')
    expect(missing()).not.toBeInTheDocument()
    await user.click(save())
    await waitFor(() => expect(backend.callsTo(PATCHED, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(PATCHED, 'PATCH')[0].body).toEqual({ defaultPaymentTermsDays: 45, mandant: '100' })
    // Saved, the next emptying is said on the next «Speichern», not while the user types.
    await screen.findByText(t('business.saved'))
    await user.clear(days)
    expect(missing()).not.toBeInTheDocument()
  })

  it('a typed 0 is saved as 0: payable at once', async () => {
    const { backend, user, save } = render()
    await keyByKey(user, field('paymentTerms'), '0')
    await user.click(save())
    await waitFor(() => expect(backend.callsTo(PATCHED, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(PATCHED, 'PATCH')[0].body).toEqual({ defaultPaymentTermsDays: 0 })
    expect(missing()).not.toBeInTheDocument()
  })

  it('emptied and typed back to what was saved, there is nothing to save', async () => {
    const { backend, user, save } = render()
    const days = field('paymentTerms')
    await user.clear(days)
    await user.type(days, '30')
    await user.click(save())
    expect(await screen.findByText(t('common.noChanges'))).toBeInTheDocument()
    expect(backend.callsTo(PATCHED, 'PATCH')).toHaveLength(0)
  })
})
