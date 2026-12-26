// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MantineProvider } from '@mantine/core'
import { testTheme } from '../../../../test/testTheme'
import i18n from '../../../../i18n'
import { ApiError } from '../../../../api/client'
import { OdometerTab } from './OdometerTab'
import type { VehicleOdometerReadingRead } from '../../../../api/types'
import { enterDate } from '../../../../test/enterDate'

// KAN-160 exit criterion 2: a kilometre cell renders through formatNumber
// — `12'500` under every UI language, fr-CH included, never the runtime's
// own CLDR grouping (U+2019 under ICU 77, a narrow space under fr-CH).

afterEach(async () => {
  await i18n.changeLanguage('de')
})

const READING: VehicleOdometerReadingRead = {
  id: 'r1',
  value: 12500,
  readingDate: '2026-03-05',
  source: 'manual',
  implausible: false,
} as VehicleOdometerReadingRead

describe('OdometerTab', () => {
  it("renders a kilometre reading as 12'500 under the French UI", async () => {
    await i18n.changeLanguage('fr')
    render(
      <MantineProvider theme={testTheme} env="test">
        <OdometerTab readings={[READING]} loading={false} onAdd={vi.fn()} />
      </MantineProvider>,
    )
    expect(screen.getByText("12'500")).toBeInTheDocument()
  })

  // KAN-437: a refused reading is said in the UI language — here a NUL
  // character the API refuses (KAN-387), in Italian — never in its English.
  it('says a refused reading by its reason in Italian, never in the API\'s English text', async () => {
    await i18n.changeLanguage('it')
    const refused = new ApiError(422, 'unprocessable_entity', 'The request contains a character that is not allowed (NUL, U+0000).', {
      reason: 'nul_character',
      location: 'body',
    })
    render(
      <MantineProvider theme={testTheme} env="test">
        <OdometerTab readings={[]} loading={false} onAdd={() => Promise.reject(refused)} />
      </MantineProvider>,
    )

    fireEvent.change(screen.getByRole('textbox', { name: i18n.t('vehicleDetail.odometer.value') }), { target: { value: '12500' } })
    enterDate(screen.getByLabelText(i18n.t('vehicleDetail.odometer.date')), '2026-10-26')
    fireEvent.click(screen.getByRole('button', { name: i18n.t('vehicleDetail.odometer.record') }))

    expect(await screen.findByText(i18n.t('apiRefusal.reasons.nul_character'))).toBeInTheDocument()
    expect(screen.queryByText(/NUL, U\+0000/)).not.toBeInTheDocument()
  })

  // KAN-868: «Erfassen» is never held back — it says what is missing beside the field and
  // sends nothing.
  it('recording without a reading or a date says so beside the fields and sends nothing', () => {
    const onAdd = vi.fn(async () => {})
    render(
      <MantineProvider theme={testTheme} env="test">
        <OdometerTab readings={[]} loading={false} onAdd={onAdd} />
      </MantineProvider>,
    )
    fireEvent.click(screen.getByRole('button', { name: i18n.t('vehicleDetail.odometer.record') }))
    expect(screen.getByText(i18n.t('vehicleDetail.odometer.missing.value'))).toBeInTheDocument()
    expect(screen.getByText(i18n.t('vehicleDetail.odometer.missing.date'))).toBeInTheDocument()
    expect(onAdd).not.toHaveBeenCalled()
  })

  // KAN-950 (Anto, 2026-12-03): the shared mileage field — a «-» refused in place, a reading below
  // the car's current one sent only once confirmed.
  it('refuses a minus sign at the field and sends nothing', () => {
    const onAdd = vi.fn(async () => {})
    render(
      <MantineProvider theme={testTheme} env="test">
        <OdometerTab readings={[READING]} loading={false} onAdd={onAdd} />
      </MantineProvider>,
    )
    const field = screen.getByRole('textbox', { name: i18n.t('vehicleDetail.odometer.value') })
    fireEvent.change(field, { target: { value: '-5' } })
    enterDate(screen.getByLabelText(i18n.t('vehicleDetail.odometer.date')), '2026-10-26')
    fireEvent.click(screen.getByRole('button', { name: i18n.t('vehicleDetail.odometer.record') }))
    expect(field).toHaveValue('-5')
    expect(screen.getByText(i18n.t('common.mileage.invalid'))).toBeInTheDocument()
    expect(onAdd).not.toHaveBeenCalled()
  })

  it('a reading below the current one names it and is recorded once confirmed', async () => {
    const onAdd = vi.fn(async () => {})
    const older = { ...READING, id: 'r0', value: 30000, readingDate: '2025-01-01' } as VehicleOdometerReadingRead
    render(
      <MantineProvider theme={testTheme} env="test">
        <OdometerTab readings={[older, READING]} loading={false} onAdd={onAdd} />
      </MantineProvider>,
    )
    // The current reading is the latest by date (12'500 of 2026-03-05), not the highest.
    fireEvent.change(screen.getByRole('textbox', { name: i18n.t('vehicleDetail.odometer.value') }), { target: { value: '12000' } })
    enterDate(screen.getByLabelText(i18n.t('vehicleDetail.odometer.date')), '2026-10-26')
    expect(screen.getByTestId('mileage-below-last')).toHaveTextContent(i18n.t('common.mileage.belowLast', { last: "12'500 km" }))
    fireEvent.click(screen.getByRole('button', { name: i18n.t('vehicleDetail.odometer.record') }))
    expect(screen.getByText(i18n.t('common.mileage.confirmMissing'))).toBeInTheDocument()
    expect(onAdd).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('checkbox', { name: i18n.t('common.mileage.confirmLower', { km: "12'000 km" }) }))
    fireEvent.click(screen.getByRole('button', { name: i18n.t('vehicleDetail.odometer.record') }))
    await waitFor(() => expect(onAdd).toHaveBeenCalledWith(12000, '2026-10-26', 'manual'))
  })

  it('a date that cannot be read is refused at the field and nothing is recorded (KAN-1045)', () => {
    const onAdd = vi.fn(async () => {})
    render(
      <MantineProvider theme={testTheme} env="test">
        <OdometerTab readings={[]} loading={false} onAdd={onAdd} />
      </MantineProvider>,
    )
    const date = screen.getByLabelText(i18n.t('vehicleDetail.odometer.date'))
    fireEvent.change(screen.getByRole('textbox', { name: i18n.t('vehicleDetail.odometer.value') }), { target: { value: '12500' } })
    enterDate(date, '2026-10-26')
    enterDate(date, '2026-02-31')
    fireEvent.click(screen.getByRole('button', { name: i18n.t('vehicleDetail.odometer.record') }))
    // The form still holds 26.10.2026: sending it would record a day the field does not show.
    expect(date).toHaveValue('31.02.2026')
    expect(date).toHaveFocus()
    expect(screen.getByRole('alert')).toHaveTextContent(i18n.t('common.dateInput.invalid'))
    expect(onAdd).not.toHaveBeenCalled()
  })
})
