// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen } from '@testing-library/react'
import { radius } from '@nexotec/ui-kit'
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

function render() {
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
})
