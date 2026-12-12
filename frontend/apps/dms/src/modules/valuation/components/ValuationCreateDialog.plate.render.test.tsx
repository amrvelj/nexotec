// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, screen, within } from '@testing-library/react'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { ValuationCreateDialog } from './ValuationCreateDialog'
import type { ValuationRead } from '../../../api/types'

// KAN-1111: «Neu bewerten» copied the replaced valuation's plate as it was typed («ZH348117»); it
// prefills the register's one spelling, «ZH 348117», as the detail shows it (KAN-948). A plate that
// is no Swiss plate stays as typed.

const SUPERSEDED = {
  id: 'val-0',
  valuationNumber: 'BW-2026-0007',
  vehicleVin: 'WVWZZZ1KZAW574099',
  vehicleMake: 'VW',
  vehicleModel: 'Golf',
  vehicleTrim: null,
  vehiclePlate: 'ZH348117',
  vehicleFirstRegistration: '2021-04-01',
  mileage: 80000,
  contactId: null,
  contactLabel: null,
} as unknown as ValuationRead

function install() {
  return installFakeBackend([
    { method: 'GET', match: /^\/integrations\/capabilities\/valuation$/, handler: () => ({ capabilityCode: 'valuation', granted: false }) },
  ])
}

afterEach(() => cleanup())

describe('ValuationCreateDialog — the plate in one spelling (KAN-1111)', () => {
  it('«Neu bewerten» prefills a Swiss plate in the register spelling', async () => {
    install()
    renderWithProviders(<ValuationCreateDialog opened onClose={() => {}} onCreated={() => {}} supersedes={SUPERSEDED} />)
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByRole('textbox', { name: i18n.t('valuationCreate.plate') })).toHaveValue('ZH 348117')
  })

  it('keeps a plate that is no Swiss plate as it was', async () => {
    install()
    renderWithProviders(
      <ValuationCreateDialog opened onClose={() => {}} onCreated={() => {}} supersedes={{ ...SUPERSEDED, vehiclePlate: 'D-M 1234' } as ValuationRead} />,
    )
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByRole('textbox', { name: i18n.t('valuationCreate.plate') })).toHaveValue('D-M 1234')
  })
})
