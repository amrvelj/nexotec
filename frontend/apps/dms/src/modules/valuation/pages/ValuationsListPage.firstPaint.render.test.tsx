// @vitest-environment jsdom
import { describe, it } from 'vitest'
import i18n from '../../../i18n'
import { expectDefaultColumnsFromTheFirstPaint } from '../../../test/gridFirstPaint'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ValuationsListPage } from './ValuationsListPage'

// KAN-946: the served grid schema used to be the only source of the default columns, so every
// column but the locked ones was hidden until it had answered.
describe('ValuationsListPage', () => {
  it('shows its default columns before the served schema has answered', async () => {
    await expectDefaultColumnsFromTheFirstPaint({
      path: '/v1/valuations',
      schemaPath: /^\/valuations\/grid-schema$/,
      listPath: /^\/valuations$/,
      routes: [
        { match: /^\/valuations$/, handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }) },
      ],
      open: () => void renderWithProviders(<ValuationsListPage />, { route: '/valuations' }),
      defaults: [
        i18n.t('valuationsList.columns.plate'),
        i18n.t('valuationsList.columns.mileage'),
        i18n.t('valuationsList.columns.status'),
      ],
    })
  })
})
