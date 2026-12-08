// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { nameValuationCar } from '../test/nameValuationCar'
import { installFakeBackend } from '../../../test/fakeBackend'
import { ValuationCreateDialog } from './ValuationCreateDialog'
import type { ValuationRead } from '../../../api/types'

// KAN-950 (Anto, 2026-12-03): the valuation's mileage is the shared mileage field — a «-» refused
// in place and nothing sent; on «Neu bewerten» a mileage below the superseded valuation's names it
// and is sent only once confirmed.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)

function install() {
  return installFakeBackend([
    {
      method: 'GET',
      match: /^\/vehicle-mdm\/veh-1\/odometer-readings$/,
      handler: () => [{ id: 'r1', value: 64000, readingDate: '2026-10-12', source: 'service_visit', implausible: false }],
    },
    { method: 'GET', match: /^\/integrations\/capabilities\/valuation$/, handler: () => ({ capabilityCode: 'valuation', granted: false }) },
    { method: 'POST', match: /^\/valuations$/, handler: () => ({ __status: 201, body: { id: 'val-1' } }) },
  ])
}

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
  contactId: null,
  contactLabel: null,
} as unknown as ValuationRead

async function fillOffer(user: ReturnType<typeof userEvent.setup>, dialog: HTMLElement) {
  await user.type(within(dialog).getByLabelText(t('valuationCreate.finalOffer'), { exact: false }), '12000')
  await nameValuationCar(user, dialog)
}

afterEach(() => cleanup())

describe('ValuationCreateDialog — the shared mileage field (KAN-950)', () => {
  it('refuses a minus sign in place and sends nothing', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderWithProviders(<ValuationCreateDialog opened onClose={() => {}} onCreated={() => {}} />)
    const dialog = await screen.findByRole('dialog', { name: t('valuationCreate.title') })
    await fillOffer(user, dialog)
    const field = within(dialog).getByRole('textbox', { name: t('valuationCreate.mileage') })
    await user.type(field, '-5')
    await user.click(within(dialog).getByRole('button', { name: t('valuationCreate.submit') }))
    expect(field).toHaveValue('-5')
    expect(within(dialog).getByText(t('common.mileage.invalid'))).toBeInTheDocument()
    expect(backend.callsTo(/^\/valuations$/, 'POST')).toHaveLength(0)
  })

  it('on «Neu bewerten» a mileage below the last valuation names it and is sent once confirmed', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderWithProviders(<ValuationCreateDialog opened onClose={() => {}} onCreated={() => {}} supersedes={SUPERSEDED} />)
    const dialog = await screen.findByRole('dialog')
    await fillOffer(user, dialog)
    const field = within(dialog).getByRole('textbox', { name: t('valuationCreate.mileage') })
    expect(field).toHaveValue('80000')
    await user.clear(field)
    await user.type(field, '70000')
    expect(within(dialog).getByTestId('mileage-below-last')).toHaveTextContent(t('common.mileage.belowLast', { last: "80'000 km" }))
    await user.click(within(dialog).getByRole('button', { name: t('valuationCreate.submit') }))
    expect(await within(dialog).findByText(t('common.mileage.confirmMissing'))).toBeInTheDocument()
    expect(backend.callsTo(/^\/valuations$/, 'POST')).toHaveLength(0)

    await user.click(within(dialog).getByRole('checkbox', { name: t('common.mileage.confirmLower', { km: "70'000 km" }) }))
    await user.click(within(dialog).getByRole('button', { name: t('valuationCreate.submit') }))
    await waitFor(() => expect(backend.callsTo(/^\/valuations$/, 'POST')).toHaveLength(1))
    expect(backend.callsTo(/^\/valuations$/, 'POST')[0].body).toMatchObject({ mileage: 70000, supersedesValuationId: 'val-0' })
  })

  it("requested from a car's record, its last reading counts (review finding)", async () => {
    const user = userEvent.setup()
    const backend = install()
    renderWithProviders(
      <ValuationCreateDialog
        opened
        onClose={() => {}}
        onCreated={() => {}}
        vehicle={{ vehicleId: 'veh-1', vin: 'WVWZZZ1KZAW574099', firstRegistrationDate: '2021-04-01', make: 'VW', model: 'Golf', trim: null }}
      />,
    )
    const dialog = await screen.findByRole('dialog', { name: t('valuationCreate.title') })
    await waitFor(() => expect(backend.callsTo(/odometer-readings$/, 'GET')).toHaveLength(1))
    await user.type(within(dialog).getByLabelText(t('valuationCreate.finalOffer'), { exact: false }), '12000')
    const field = within(dialog).getByRole('textbox', { name: t('valuationCreate.mileage') })
    await user.type(field, '60000')
    expect(within(dialog).getByTestId('mileage-below-last')).toHaveTextContent(t('common.mileage.belowLast', { last: "64'000 km" }))
    await user.click(within(dialog).getByRole('button', { name: t('valuationCreate.submit') }))
    expect(backend.callsTo(/^\/valuations$/, 'POST')).toHaveLength(0)
  })

  it("«Neu bewerten» checks against the car's record readings, not only the replaced valuation (re-review finding)", async () => {
    const user = userEvent.setup()
    const backend = install()
    renderWithProviders(
      <ValuationCreateDialog
        opened
        onClose={() => {}}
        onCreated={() => {}}
        supersedes={{ ...SUPERSEDED, mileage: 50000, vehicleId: 'veh-1' } as ValuationRead}
      />,
    )
    const dialog = await screen.findByRole('dialog')
    await waitFor(() => expect(backend.callsTo(/odometer-readings$/, 'GET')).toHaveLength(1))
    const field = within(dialog).getByRole('textbox', { name: t('valuationCreate.mileage') })
    await user.clear(field)
    await user.type(field, '60000') // above the replaced valuation's 50'000, below the car's 64'000
    expect(within(dialog).getByTestId('mileage-below-last')).toHaveTextContent(t('common.mileage.belowLast', { last: "64'000 km" }))
  })
})
