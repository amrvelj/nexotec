// @vitest-environment jsdom
import { describe, it } from 'vitest'
import i18n from '../../../i18n'
import { expectDefaultColumnsFromTheFirstPaint } from '../../../test/gridFirstPaint'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { StockListPage } from './StockListPage'

// KAN-946: the served grid schema used to be the only source of the default columns, so every
// column but the locked ones was hidden until it had answered.
describe('StockListPage', () => {
  it('shows its default columns before the served schema has answered', async () => {
    await expectDefaultColumnsFromTheFirstPaint({
      path: '/v1/inventory/stock-items',
      schemaPath: /^\/inventory\/stock-items\/grid-schema$/,
      listPath: /^\/inventory\/stock-items$/,
      routes: [
        { match: /^\/inventory\/stock-items$/, handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }) },
      ],
      open: () => void renderWithProviders(<StockListPage />, { route: '/stock' }),
      defaults: [
        i18n.t('stockList.columns.lifecycleStatus'),
        i18n.t('stockList.columns.effectivePrice'),
        i18n.t('stockList.columnsShort.odometerKm'),
      ],
    })
  })
})
