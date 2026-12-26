// @vitest-environment jsdom
import { describe, it } from 'vitest'
import i18n from '../../../i18n'
import { expectDefaultColumnsFromTheFirstPaint } from '../../../test/gridFirstPaint'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { VehiclesListPage } from './VehiclesListPage'

// KAN-946: the served grid schema used to be the only source of the default columns, so every
// column but the locked ones was hidden until it had answered.
describe('VehiclesListPage', () => {
  it('shows its default columns before the served schema has answered', async () => {
    await expectDefaultColumnsFromTheFirstPaint({
      path: '/v1/vehicle-mdm/search',
      schemaPath: /^\/vehicle-mdm\/grid-schema$/,
      listPath: /^\/vehicle-mdm\/search$/,
      routes: [
        { match: /^\/vehicle-mdm\/search$/, handler: () => ({ resolved: null, pickerCandidates: [], filtered: { items: [], nextCursor: null, total: 0, totalIsEstimate: false } }) },
      ],
      open: () => void renderWithProviders(<VehiclesListPage />, { route: '/vehicles' }),
      defaults: [
        i18n.t('vehiclesList.columns.plate'),
        i18n.t('vehiclesList.columns.vin'),
        i18n.t('vehiclesList.columns.make'),
      ],
    })
  })
})
