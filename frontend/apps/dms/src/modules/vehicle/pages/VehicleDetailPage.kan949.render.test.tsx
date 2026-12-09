// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen } from '@testing-library/react'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { VehicleDetailPage } from './VehicleDetailPage'

// KAN-949 (E2E 2026-12-03): the Vehicle 360 read «F-000004» and the VIN as its title; the
// car's make and model (the record's catalogue match) name it, the vehicle number stays the
// business key. And the page called one thing «Kennzeichen» (tab) and «Kontrollschild»
// (button): the cantonal plate is the Kontrollschild (PRD-Vehicles, ADR-039).

const ID = 'veh-949'
const BASE = {
  id: ID, vin: 'U5YH2G1AAKL000949', vehicleNumber: 'F-000004', stammnummer: null, typeApprovalNumber: null,
  mergedIntoVehicleId: null, vehicleStatus: 'active', firstRegistrationDate: '2020-09-02', stockItem: null,
  version: 1, createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
}
const MATCHED = { ...BASE, catalogueVariantId: 'var-1', catalogueMatchStatus: 'matched', make: 'Kia', model: 'ProCeed' }
const UNMATCHED = { ...BASE, catalogueVariantId: null, catalogueMatchStatus: 'unverified', make: null, model: null }

function renderVehicle(vehicle: typeof MATCHED | typeof UNMATCHED) {
  installFakeBackend([
    { match: new RegExp(`^/vehicle-mdm/${ID}$`), handler: () => vehicle },
    { match: new RegExp(`^/vehicle-mdm/${ID}/plates$`), handler: () => [] },
    { match: new RegExp(`^/vehicle-mdm/${ID}/party-roles$`), handler: () => [] },
    { match: new RegExp(`^/vehicle-mdm/${ID}/odometer-readings$`), handler: () => [] },
    { match: new RegExp(`^/vehicle-mdm/${ID}/accessories$`), handler: () => [] },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/vehicles/:id" element={<VehicleDetailPage />} />
    </Routes>,
    { route: `/vehicles/${ID}` },
  )
}

afterEach(async () => {
  cleanup()
  await i18n.changeLanguage('de')
})

describe('Vehicle 360 — the car has a readable title (KAN-949)', () => {
  it('titles a matched car by make and model, with the vehicle number and VIN as its key', async () => {
    renderVehicle(MATCHED)
    const title = await screen.findByText('Kia ProCeed')
    // The header's title and its business key sit side by side.
    expect(title.nextElementSibling).toHaveTextContent(/^F-000004 · U5YH2G1AAKL000949$/)
  })

  it('titles a record without a catalogue match by its vehicle number, never blank', async () => {
    renderVehicle(UNMATCHED)
    const title = (await screen.findAllByText('F-000004')).find((el) => el.nextElementSibling?.textContent === 'U5YH2G1AAKL000949')
    expect(title).toBeDefined()
  })
})

describe('Vehicle 360 — one word for the plate (KAN-949)', () => {
  it('names the tab with the word the record button uses', async () => {
    renderVehicle(MATCHED)
    const tab = await screen.findByRole('tab', { name: /^Kontrollschilder/ })
    expect(tab).toBeInTheDocument()
    expect(i18n.t('vehicleDetail.header.recordPlate')).toBe('Kontrollschild erfassen')
    expect(i18n.t('vehicleDetail.plates.plate')).toBe('Kontrollschild')
    expect(screen.queryByText(/Kennzeichen/)).toBeNull()
  })
})
