// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { contact } from '../../../../test/fixtures'
import { expectRowMenuLinks } from '../../../../test/rowMenuLink'
import { ContactDetailPage } from '../../pages/ContactDetailPage'
import type { ContactVehicleRead } from '../../../../api/types'

// KAN-947 (FR-UI-05) — Contact 360's «Fahrzeuge» tab: a row opens the car's Vehicle 360, and its
// row menu leads with «Fahrzeug öffnen», then «In neuem Tab öffnen» and «Link kopieren» — for every
// role, not only one that may end an entry. A row a vehicle merge kept as history opens the
// record the car lives on now (KAN-680).

vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize()
    return {
      getVirtualItems: () => Array.from({ length: count }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
    }
  },
}))

function vehicleParty(over: Partial<ContactVehicleRead> = {}): ContactVehicleRead {
  return {
    id: 'party-1',
    contactId: 'c1',
    vehicleId: 'v1',
    role: 'owner',
    effectiveFrom: '2026-01-01T00:00:00Z',
    effectiveTo: null,
    vehicle: { id: 'v1', vin: 'WVWZZZ1JZXW000001', vehicleNumber: 'V-000001', make: 'Volkswagen', model: 'Golf', modelYear: 2020, trim: null },
    otherParties: [],
    stockItem: null,
    createdAt: '2026-01-01T00:00:00Z',
    updatedAt: '2026-01-01T00:00:00Z',
    ...over,
  } as ContactVehicleRead
}

function install(vehicles: ContactVehicleRead[]) {
  return installFakeBackend([
    { match: /^\/contacts\/c1$/, handler: () => contact({ id: 'c1' }) },
    { match: /^\/contacts\/c1\/phones$/, handler: () => ({ items: [] }) },
    { match: /^\/contacts\/c1\/emails$/, handler: () => ({ items: [] }) },
    { match: /^\/contacts\/c1\/external-ids$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/contacts\/c1\/audit-log$/, handler: () => ({ items: [], nextCursor: null }) },
    { method: 'GET', match: /^\/sales\/offers$/, handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }) },
    { method: 'GET', match: /^\/sales\/contracts$/, handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }) },
    { match: /^\/contacts\/c1\/vehicles$/, handler: () => ({ items: vehicles }) },
  ])
}

function renderDetail() {
  renderWithProviders(
    <Routes>
      <Route path="/contacts/:id" element={<ContactDetailPage />} />
      <Route path="/vehicles/:id" element={<div>Vehicle 360 page</div>} />
    </Routes>,
    { route: '/contacts/c1?tab=vehicles' },
  )
}

async function rowOf(vin: string) {
  const cell = await screen.findByText(vin)
  const row = cell.closest('[role="row"]')
  if (!(row instanceof HTMLElement)) throw new Error('no row')
  return row
}

afterEach(() => cleanup())

describe('VehiclesTab row link (KAN-947, FR-UI-05)', () => {
  it('the row is a link to the car’s Vehicle 360', async () => {
    install([vehicleParty()])
    renderDetail()
    const row = await rowOf('WVWZZZ1JZXW000001')
    expect(row.querySelector('a.dg-row-link')?.getAttribute('href')).toBe('/vehicles/v1')
  })

  it('the row menu leads with «Fahrzeug öffnen», then the two link items', async () => {
    install([vehicleParty()])
    renderDetail()
    const row = await rowOf('WVWZZZ1JZXW000001')
    const user = userEvent.setup()
    await expectRowMenuLinks(
      user,
      within(row).getByRole('button', { name: i18n.t('common.rowActionsLabel') }),
      [i18n.t('contactDetail.vehicles.openVehicle')],
      '/vehicles/v1',
    )
  })

  it('«Fahrzeug öffnen» navigates to the car', async () => {
    install([vehicleParty()])
    renderDetail()
    const row = await rowOf('WVWZZZ1JZXW000001')
    const user = userEvent.setup()
    await user.click(within(row).getByRole('button', { name: i18n.t('common.rowActionsLabel') }))
    await user.click(await screen.findByRole('menuitem', { name: i18n.t('contactDetail.vehicles.openVehicle') }))
    expect(await screen.findByText('Vehicle 360 page')).toBeInTheDocument()
  })

  it('a row a vehicle merge kept as history opens the surviving record', async () => {
    install([
      vehicleParty({
        effectiveTo: '2026-03-01T00:00:00Z',
        mergedIntoVehicleId: 'v-survivor',
        mergedIntoVehicleVin: 'WVWZZZ1JZXW000009',
      } as Partial<ContactVehicleRead>),
    ])
    renderDetail()
    const row = await rowOf('WVWZZZ1JZXW000001')
    expect(row.querySelector('a.dg-row-link')?.getAttribute('href')).toBe('/vehicles/v-survivor')
  })
})
