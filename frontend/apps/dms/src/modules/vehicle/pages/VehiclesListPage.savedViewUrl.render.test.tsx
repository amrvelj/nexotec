// @vitest-environment jsdom
import { describe, it, vi } from 'vitest'
import { screen } from '@testing-library/react'
import type { FilterPredicate } from '@nexotec/ui-kit'
import userEvent from '@testing-library/user-event'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { SavedViewUrlProbe, expectViewInUrl, seedSavedView } from '../../../test/savedViewUrl'
import { VehiclesListPage } from './VehiclesListPage'

// KAN-1107 on the Vehicles grid, which KAN-461 PR-3 gave filters and saved
// views: applying a view writes its sort, then its filters; both must land in
// the URL over a sort it already held.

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

const PREDICATE: FilterPredicate = { id: 'p1', fieldId: 'vehicleStatus', type: 'select', condition: 'is', value: 'active' }

describe('VehiclesListPage — applying a saved view (KAN-1107)', () => {
  it('puts both the view’s sort and its filters into the URL, over a sort the URL already held', async () => {
    seedSavedView('mdm.vehicles.list', {
      id: 'v1',
      name: 'Aktive nach Marke',
      snapshot: { sort: [{ field: 'make', direction: 'desc' }], filters: [PREDICATE] },
    })
    installFakeBackend([
      {
        method: 'GET',
        match: /^\/vehicle-mdm\/search$/,
        handler: () => ({ resolved: null, pickerCandidates: [], filtered: { items: [], nextCursor: null, total: 0, totalIsEstimate: false } }),
      },
    ])
    renderWithProviders(
      <>
        <SavedViewUrlProbe />
        <VehiclesListPage />
      </>,
      { route: '/vehicles?sort=vin:asc' },
    )

    // KAN-1207: an own view is a tab on the toolbar line.
    await userEvent.setup().click(await screen.findByRole('button', { name: /^Aktive nach Marke/ }))
    await expectViewInUrl('make:desc', [PREDICATE])
  })
})
