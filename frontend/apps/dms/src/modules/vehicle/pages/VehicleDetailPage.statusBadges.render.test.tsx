// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, within } from '@testing-library/react'
import { radius, semantic } from '@nexotec/ui-kit'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { VehicleDetailPage } from './VehicleDetailPage'

// KAN-947 (step 4) — Vehicle 360 drew its status and catalogue match as square, upper-case Mantine
// badges («AKTIV», «UNBESTÄTIGT»); every other status in the product is the kit's pill. The header and
// the identity card now use the kit's VehicleStatusBadge and CatalogueMatchBadge.

const ID = 'veh-1'
const vehicle = {
  id: ID, vin: 'WVWZZZ1JZXW000001', vehicleNumber: 'F-000001', stammnummer: null, typeApprovalNumber: null,
  catalogueVariantId: null, mergedIntoVehicleId: null, catalogueMatchStatus: 'unverified', vehicleStatus: 'stolen',
  firstRegistrationDate: '1999-04-01', version: 1, createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
}

afterEach(() => cleanup())

// The second slice: the header's plate, the party role, «Wechselschild» and the odometer warning.
const plate = {
  id: 'p-1', plate: 'ZH 123456', canton: 'ZH', validFrom: '2024-03-01', validTo: null, isInterchangeable: true,
  plateGroupId: 'g-1', version: 1,
}
const party = {
  id: 'vp-1', vehicleId: ID, contactId: 'c-1', role: 'owner', effectiveFrom: '2025-01-01T00:00:00Z', effectiveTo: null,
  displayName: 'Leasing AG',
}
const reading = { id: 'r-1', value: 12500, readingDate: '2026-03-05', source: 'manual', implausible: true }

function render(tab?: string, filled = false) {
  installFakeBackend([
    { match: new RegExp(`^/vehicle-mdm/${ID}$`), handler: () => (filled ? { ...vehicle, currentPlate: plate.plate } : vehicle) },
    { match: new RegExp(`^/vehicle-mdm/${ID}/plates$`), handler: () => (filled ? [plate] : []) },
    { match: new RegExp(`^/vehicle-mdm/${ID}/party-roles$`), handler: () => (filled ? [party] : []) },
    { match: new RegExp(`^/vehicle-mdm/${ID}/odometer-readings$`), handler: () => (filled ? [reading] : []) },
    { match: new RegExp(`^/vehicle-mdm/${ID}/accessories$`), handler: () => [] },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/vehicles/:id" element={<VehicleDetailPage />} />
    </Routes>,
    { route: tab ? `/vehicles/${ID}?tab=${tab}` : `/vehicles/${ID}` },
  )
}

function expectKitPill(element: HTMLElement) {
  expect(element.closest('.mantine-Badge-root')).toBeNull()
  expect(element).toHaveStyle({ borderRadius: radius.full })
  expect(getComputedStyle(element).textTransform).not.toBe('uppercase')
}

describe('Vehicle 360 — status and catalogue match are the kit pills (KAN-947)', () => {
  it('shows the status and the match as pills in sentence case', async () => {
    render()
    const status = await screen.findByText('Gestohlen')
    expectKitPill(status)
    const matches = await screen.findAllByText('Unbestätigt')
    expect(matches.length).toBeGreaterThan(0)
    matches.forEach(expectKitPill)
  })

  it("draws the header's plate and the party role as pills", async () => {
    render(undefined, true)
    const header = await screen.findByTestId('vehicle-header-plate')
    expectKitPill(within(header).getByText('ZH 123456'))
    expectKitPill(await screen.findByText('Eigentümer'))
  })

  it('draws «Wechselschild» on the Plates tab as a pill', async () => {
    render('plates', true)
    expectKitPill(await screen.findByText('Wechselschild'))
  })

  it("draws the odometer's «Unplausibel» as the kit's warning pill", async () => {
    render('odometer', true)
    const warning = await screen.findByText('Unplausibel')
    expectKitPill(warning)
    expect(warning).toHaveStyle({ color: semantic.warning.text })
  })
})
