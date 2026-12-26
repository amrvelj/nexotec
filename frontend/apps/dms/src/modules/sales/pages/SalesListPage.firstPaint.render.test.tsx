// @vitest-environment jsdom
import { describe, it } from 'vitest'
import i18n from '../../../i18n'
import { expectDefaultColumnsFromTheFirstPaint } from '../../../test/gridFirstPaint'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { SalesListPage } from './SalesListPage'

// KAN-946: the served grid schema used to be the only source of the default columns, so every
// column but the locked ones was hidden until it had answered.
describe('SalesListPage', () => {
  it('shows its default columns before the served schema has answered', async () => {
    await expectDefaultColumnsFromTheFirstPaint({
      path: '/v1/sales/deals',
      schemaPath: /^\/sales\/deals\/grid-schema$/,
      listPath: /^\/sales\/deals$/,
      routes: [
        { match: /^\/sales\/deals$/, handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }) },
      ],
      open: () => void renderWithProviders(<SalesListPage />, { route: '/sales' }),
      defaults: [
        i18n.t('salesList.columns.contact'),
        i18n.t('salesList.columns.status'),
        i18n.t('salesList.columns.margin'),
      ],
    })
  })
})
