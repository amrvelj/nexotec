// @vitest-environment jsdom
import { beforeEach, describe, expect, it } from 'vitest'
import { fireEvent, screen, waitFor } from '@testing-library/react'
import { ApiError } from '../../../../api/client'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { IdentityTab } from './IdentityTab'
import type { VehicleMdmRead } from '../../../../api/types'
import { typedDay } from '../../../../test/enterDate'

// KAN-1313 — a Stammnummer typed as the Fahrzeugausweis prints it was refused
// with the general «Einige Angaben sind ungültig»; the server now takes the
// dots, and a number that is really wrong is named with the form it wants.
// KAN-1314 — «Erstinverkehrsetzung» opened a plain text box that refused
// «15.03.2021»; it now opens the date field the configurator uses.

const vehicle: VehicleMdmRead = {
  id: '01a0af73-6570-7571-9170-ec0f5b17f9ac',
  vehicleNumber: 'F-000469',
  vin: 'WVWZZZCDZMW000113',
  stammnummer: null,
  typeApprovalNumber: null,
  catalogueVariantId: null,
  mergedIntoVehicleId: null,
  catalogueMatchStatus: 'unverified',
  vehicleStatus: 'active',
  firstRegistrationDate: null,
  version: 1,
  createdAt: '2026-01-01T00:00:00Z',
  updatedAt: '2026-01-01T00:00:00Z',
}

function renderTab(onSaveField: (patch: Record<string, unknown>) => Promise<void>) {
  return renderWithProviders(
    <IdentityTab
      vehicle={vehicle}
      parties={[]}
      formerParties={[]}
      onSaveField={onSaveField}
      onReload={() => {}}
      onAllocate={async () => {}}
      allocating={false}
      onAllocatingChange={() => {}}
      contactCandidates={[]}
      contactSearch=""
      onContactSearchChange={() => {}}
      onContactOverlayClose={() => {}}
    />,
  )
}

function openEditor(field: string) {
  fireEvent.click(screen.getByRole('button', { name: i18n.t('common.editField', { field }) }))
}

describe('vehicle page identity fields (KAN-1313, KAN-1314)', () => {
  beforeEach(() => {
    installFakeBackend([])
    void i18n.changeLanguage('de')
  })

  it('names the Stammnummer form when the server refuses the number', async () => {
    const refused = new ApiError(422, 'validation_error', 'Request validation failed', {
      errors: [{ loc: ['body', 'stammnummer'], msg: 'Value error', type: 'value_error' }],
    })
    renderTab(async () => {
      throw refused
    })
    const field = i18n.t('vehicleDetail.identity.stammnummer')

    openEditor(field)
    const input = screen.getByRole('textbox')
    fireEvent.change(input, { target: { value: '123.456.78' } })
    fireEvent.keyDown(input, { key: 'Enter' })

    expect(await screen.findByText(i18n.t('apiRefusal.fields.stammnummer'))).toBeTruthy()
    expect(screen.queryByText(i18n.t('apiRefusal.invalid'))).toBeNull()
  })

  it('edits the first registration in a date field and saves the date', async () => {
    const saved: Record<string, unknown>[] = []
    renderTab(async (patch) => {
      saved.push(patch)
    })
    const field = i18n.t('vehicleDetail.identity.firstRegistrationDate')

    openEditor(field)
    const input = screen.getByLabelText(field) as HTMLInputElement
    expect(input).toHaveAttribute('placeholder', i18n.t('common.dateInput.placeholder'))
    fireEvent.change(input, { target: { value: typedDay('2021-03-15') } })
    expect(saved).toEqual([])
    fireEvent.keyDown(input, { key: 'Enter' })

    await waitFor(() => expect(saved).toEqual([{ firstRegistrationDate: '2021-03-15' }]))
  })
})
