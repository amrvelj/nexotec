// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import type { StockItemRead } from '../../../../api/types'
import { useAttachConfiguration } from './useAttachConfiguration'

// KAN-950 (re-review finding): «Konfiguration zuordnen» on a car that already has its
// vehicle record hands that record to the configurator, so the mileage typed there is
// checked against the car's readings (`knownVehicleId`, `useVehicleLastKnownMileage`).

const seen: Array<string | null | undefined> = []
vi.mock('../../../vehicle', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../vehicle')>()
  return {
    ...actual,
    ConfiguratorOverlay: (props: { knownVehicleId?: string | null }) => {
      seen.push(props.knownVehicleId)
      return <section aria-label="configurator stand-in" />
    },
  }
})

const ITEM = { id: 's1', vin: 'WVWZZZ1KZAW000001', vehicleId: 'veh-1', version: 3 } as StockItemRead

function Opener() {
  const open = useAttachConfiguration(ITEM)
  return <button onClick={open}>open</button>
}

describe('useAttachConfiguration — the car\'s record reaches the configurator (KAN-950)', () => {
  it('passes the stock car\'s vehicle record as knownVehicleId', async () => {
    installFakeBackend([])
    renderWithProviders(<Opener />)
    await userEvent.setup().click(screen.getByRole('button', { name: 'open' }))
    expect(await screen.findByRole('region', { name: 'configurator stand-in' })).toBeInTheDocument()
    expect(seen.at(-1)).toBe('veh-1')
  })
})
