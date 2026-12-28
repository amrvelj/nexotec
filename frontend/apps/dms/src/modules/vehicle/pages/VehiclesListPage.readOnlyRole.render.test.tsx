// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_GATED_CAPABILITIES, installFakeBackend, readerSession } from '../../../test/fakeBackend'
import type { VehicleListItem } from '../../../api/types'
import { VehiclesListPage } from './VehiclesListPage'

// KAN-1649 — the vehicle list offers «Neues Fahrzeug» and the rows' writes only with `vehicle_mdm`.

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

const vehicle = {
  id: 'veh-1', vin: 'WVWZZZ1JZXW000001', vehicleNumber: 'F-000001', stammnummer: null, typeApprovalNumber: null,
  catalogueVariantId: null, mergedIntoVehicleId: null, catalogueMatchStatus: 'unverified', vehicleStatus: 'active', identifierKind: 'vin',
  firstRegistrationDate: '1999-04-01', version: 1, createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
} as VehicleListItem

function render(writableCapabilities: string[], items = [vehicle]) {
  installFakeBackend([
    readerSession({}, { writableCapabilities }),
    {
      match: /^\/vehicle-mdm\/search$/,
      handler: () => ({ resolved: null, pickerCandidates: [], filtered: { items, nextCursor: null, total: items.length, totalIsEstimate: false } }),
    },
  ])
  renderWithProviders(<VehiclesListPage />, { route: '/vehicles' })
}

async function rowMenu() {
  await userEvent.setup().click(await screen.findByRole('button', { name: i18n.t('common.rowActionsLabel') }))
  return within(await screen.findByRole('menu')).getAllByRole('menuitem').map((item) => item.textContent)
}
const reads = () => [
  i18n.t('vehiclesList.rowActions.open'),
  i18n.t('common.rowMenuLink.openInNewTab'),
  i18n.t('common.rowMenuLink.copyLink'),
  i18n.t('vehicleDetail.header.copyVin'),
]
const newVehicle = () => screen.queryAllByRole('button', { name: i18n.t('vehiclesList.newVehicle') })

afterEach(() => cleanup())

describe('the vehicle list by right (KAN-1649)', () => {
  it('without `vehicle_mdm`: a row opens and copies, and no vehicle is created', async () => {
    render([])
    expect(await rowMenu()).toEqual(reads())
    expect(newVehicle()).toEqual([])
  })

  it('without `vehicle_mdm` an empty list offers none either', async () => {
    render([], [])
    await screen.findByText(i18n.t('vehiclesList.emptyState.title'))
    expect(newVehicle()).toEqual([])
  })

  it('with every right as before', async () => {
    render(ALL_GATED_CAPABILITIES)
    const items = await rowMenu()
    for (const key of ['allocate', 'recordPlate', 'requestValuation', 'merge']) expect(items).toContain(i18n.t(`vehicleDetail.header.${key}`))
    expect(newVehicle()).toHaveLength(1)
  })

  it('with the two rights of a valuation alone a row requests one and changes nothing of the car', async () => {
    render(['valuations', 'configurations'])
    const items = await rowMenu()
    expect(items).toContain(i18n.t('vehicleDetail.header.requestValuation'))
    expect(items).toHaveLength(reads().length + 1)
    expect(newVehicle()).toEqual([])
  })
})
