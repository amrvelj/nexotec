// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { act, cleanup, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_GATED_CAPABILITIES, installFakeBackend, readerSession } from '../../../test/fakeBackend'
import { formatNumber } from '../../../shared/format'
import { vehicleOpenState, type VehicleOpenAction } from '../components/vehicleRowMenu'
import { VehicleDetailPage } from './VehicleDetailPage'

// KAN-1649 (ADR-104, KAN-430): the car's fields, readings, accessories, plates, «Kontakt zuordnen»
// and the merge ask `vehicle_mdm`; ending a party entry asks `contact_vehicle_links`; a valuation
// asks `valuations` and `configurations`. Without the right the control is not there.

const ID = 'veh-1'
const vehicle = {
  id: ID, vin: 'WVWZZZ1JZXW000001', vehicleNumber: 'F-000001', stammnummer: '123456789', typeApprovalNumber: '1VD712',
  catalogueVariantId: null, mergedIntoVehicleId: null, catalogueMatchStatus: 'unverified', vehicleStatus: 'active',
  firstRegistrationDate: '1999-04-01', version: 1, createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
}
const plate = {
  id: 'p-1', plate: 'ZH 123456', canton: 'ZH', validFrom: '2020-01-01', validTo: null, isInterchangeable: false,
  plateGroupId: null, source: 'manual', version: 1,
}
const party = {
  id: 'vp-1', contactId: 'c-1', displayName: 'Ursula Vogt', role: 'owner',
  effectiveFrom: '2024-01-01T00:00:00Z', effectiveTo: null,
}
const reading = { id: 'o-1', value: 84210, readingDate: '2026-02-01', source: 'manual', implausible: false }
const accessory = { id: 'a-1', accessoryType: 'Anhängerkupplung', description: 'abnehmbar', validFrom: '2025-01-01', validTo: null }

function render(writableCapabilities: string[], { tab, open }: { tab?: string; open?: VehicleOpenAction } = {}) {
  const backend = installFakeBackend([
    readerSession({}, { writableCapabilities }),
    { match: new RegExp(`^/vehicle-mdm/${ID}$`), handler: () => vehicle },
    { match: new RegExp(`^/vehicle-mdm/${ID}/plates$`), handler: () => [plate] },
    { match: new RegExp(`^/vehicle-mdm/${ID}/party-roles$`), handler: () => [party] },
    { match: new RegExp(`^/vehicle-mdm/${ID}/odometer-readings$`), handler: () => [reading] },
    { match: new RegExp(`^/vehicle-mdm/${ID}/accessories$`), handler: () => [accessory] },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/vehicles/:id" element={<VehicleDetailPage />} />
    </Routes>,
    { route: `/vehicles/${ID}${tab ? `?tab=${tab}` : ''}`, routeState: open ? vehicleOpenState(open) : undefined },
  )
  return backend
}

const header = (key: string) => i18n.t(`vehicleDetail.header.${key}`)
const button = (name: string | RegExp) => screen.queryAllByRole('button', { name })
/** Everything that takes a value. */
const inputs = () => ['textbox', 'combobox', 'checkbox', 'spinbutton'].flatMap((role) => screen.queryAllByRole(role))
async function overflow() {
  await userEvent.setup().click(await screen.findByRole('button', { name: i18n.t('common.moreActions') }))
  return within(await screen.findByRole('menu')).getAllByRole('menuitem').map((item) => item.textContent)
}

afterEach(() => cleanup())

describe('Vehicle 360 for a role that may not write the vehicle (KAN-1649)', () => {
  it('has no primary, no alternative, and an overflow that only copies the VIN', async () => {
    render([])
    expect(await overflow()).toEqual([header('copyVin')])
    expect(button(header('allocate'))).toEqual([])
    expect(button(header('requestValuation'))).toEqual([])
  })

  it('shows the identity as text: the same values, no pencil, no focus stop', async () => {
    render([])
    const vin = await screen.findByText(vehicle.vin, { selector: '[style*="contents"] *' })
    expect(vin.closest('[tabindex]')).toBeNull()
    expect(document.querySelectorAll('[data-inline-editable], [data-inline-edit-pencil]')).toHaveLength(0)
    expect(inputs()).toEqual([])
    expect(screen.getByText('1VD712')).toBeInTheDocument()
    // The holder still opens; only his entry has no menu.
    expect(await screen.findByRole('button', { name: 'Ursula Vogt' })).toBeInTheDocument()
    expect(button(i18n.t('vehicleDetail.parties.entryMenu'))).toEqual([])
  })

  it.each([
    ['odometer', () => screen.findByText(formatNumber(84210)), 'vehicleDetail.odometer.record'],
    ['accessories', () => screen.findByText('Anhängerkupplung'), 'vehicleDetail.accessories.add'],
    ['plates', () => screen.findByText('ZH 123456'), 'vehicleDetail.header.recordPlate'],
  ])('the %s tab is its list alone', async (tab, shown, action) => {
    render([], { tab })
    await shown()
    expect(button(i18n.t(action))).toEqual([])
    expect(button(i18n.t('vehicleDetail.accessories.remove'))).toEqual([])
    expect(button(i18n.t('vehicleDetail.plates.end'))).toEqual([])
    expect(inputs()).toEqual([])
  })

  it.each<VehicleOpenAction>(['allocate', 'recordPlate', 'merge'])('opens nothing for a «%s» handed over in the router state', async (open) => {
    render([], { open })
    await screen.findByRole('button', { name: 'Ursula Vogt' })
    // The dialog of a tab opens after the tab change, a render later: let it.
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 100))
    })
    expect(screen.getByRole('tab', { name: i18n.t('vehicleDetail.tabs.identity') })).toHaveAttribute('aria-selected', 'true')
    expect(inputs()).toEqual([])
    expect(screen.queryByRole('dialog')).toBeNull()
  })
})

describe('Vehicle 360 with a right (KAN-1649)', () => {
  it('is as before with all of them', async () => {
    render(ALL_GATED_CAPABILITIES)
    expect(await screen.findAllByRole('button', { name: header('allocate') })).toHaveLength(2)
    expect(button(header('requestValuation'))).toHaveLength(1)
    expect(document.querySelectorAll('[data-inline-editable]')).toHaveLength(4)
    expect(await screen.findByRole('button', { name: i18n.t('vehicleDetail.parties.entryMenu') })).toBeInTheDocument()
  })

  it('`vehicle_mdm` alone allocates and edits, but ends no entry and requests no valuation', async () => {
    render(['vehicle_mdm'])
    expect(await screen.findAllByRole('button', { name: header('allocate') })).toHaveLength(2)
    expect(document.querySelectorAll('[data-inline-editable]')).toHaveLength(4)
    await screen.findByRole('button', { name: 'Ursula Vogt' })
    expect(button(i18n.t('vehicleDetail.parties.entryMenu'))).toEqual([])
    expect(button(header('requestValuation'))).toEqual([])
  })

  it('`contact_vehicle_links` alone ends an entry and does nothing else', async () => {
    render(['contact_vehicle_links'])
    expect(await screen.findByRole('button', { name: i18n.t('vehicleDetail.parties.entryMenu') })).toBeInTheDocument()
    expect(button(header('allocate'))).toEqual([])
    expect(document.querySelectorAll('[data-inline-editable]')).toHaveLength(0)
  })

  it.each([
    [['valuations'], 0],
    [['configurations'], 0],
    [['valuations', 'configurations'], 1],
  ])('«Bewertung anfordern» asks both of its rights: %j', async (rights, count) => {
    render(rights)
    await screen.findByRole('button', { name: 'Ursula Vogt' })
    expect(button(header('requestValuation'))).toHaveLength(count)
  })
})
