// @vitest-environment jsdom
import { describe, it } from 'vitest'
import i18n from '../../../i18n'
import { expectDefaultColumnsFromTheFirstPaint } from '../../../test/gridFirstPaint'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ServiceOrdersListPage } from './ServiceOrdersListPage'

// KAN-946: the served grid schema used to be the only source of the default columns, so every
// column but the locked ones was hidden until it had answered.
describe('ServiceOrdersListPage', () => {
  it('shows its default columns before the served schema has answered', async () => {
    await expectDefaultColumnsFromTheFirstPaint({
      path: '/v1/service-orders',
      schemaPath: /^\/service-orders\/grid-schema$/,
      listPath: /^\/service-orders$/,
      routes: [
        { match: /^\/service-orders$/, handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }) },
      ],
      open: () => void renderWithProviders(<ServiceOrdersListPage />, { route: '/aftersales' }),
      defaults: [
        i18n.t('serviceOrders.columns.state'),
        i18n.t('serviceOrders.columns.orderDate'),
        i18n.t('serviceOrders.columns.location'),
      ],
    })
  })
})
