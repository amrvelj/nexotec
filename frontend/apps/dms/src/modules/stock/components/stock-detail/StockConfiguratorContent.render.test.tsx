// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { configurationRead } from '../../../vehicle/test/configuratorFixtures'
import { detailsPresent } from '../../../vehicle/test/catalogueDetails'
import type { StockItemRead } from '../../../../api/types'
import { StockConfiguratorContent } from './StockConfiguratorContent'

// KAN-1090 — «Konfiguration bearbeiten» on a stock car names the car's record to the configurator,
// so a mileage below the record's last reading asks for confirmation even while the configuration
// is not (yet) linked to the record.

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

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)

describe('StockConfiguratorContent — the stock car’s record readings count (KAN-1090)', () => {
  it('a mileage below the stock car’s last reading asks for confirmation on an unlinked configuration', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      {
        method: 'GET',
        match: /^\/vehicle-mdm\/veh-1\/odometer-readings$/,
        handler: () => [{ id: 'r1', value: 41000, readingDate: '2026-11-02', source: 'service_visit', implausible: false }],
      },
      {
        method: 'GET',
        match: /\/catalogue\/variants\/v1\/specification$/,
        handler: () => ({
          hasCatalogueMatch: true, hasProviderConnection: true, packagesAvailable: true, imagesAvailable: false, details: detailsPresent,
          dealerCanUploadImages: true, options: [], colours: [], tyreSpecs: [], images: [], optionRelations: [],
        }),
      },
      { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
    ])
    const item = { id: 'item-1', vehicleId: 'veh-1' } as unknown as StockItemRead

    renderWithProviders(
      <StockConfiguratorContent
        configuration={configurationRead({ mode: 'record', mileageKm: 30000 })}
        item={item}
        canCorrectVin
        onCommitted={vi.fn()}
        onClose={vi.fn()}
      />,
    )
    const field = await screen.findByRole('textbox', { name: t('configurator.summary.mileage') })
    await user.clear(field)
    await user.type(field, '35000') // above the configuration's 30'000, below the car's 41'000

    await waitFor(() =>
      expect(screen.getByTestId('mileage-below-last')).toHaveTextContent(t('common.mileage.belowLast', { last: "41'000 km" })),
    )
  })
})
