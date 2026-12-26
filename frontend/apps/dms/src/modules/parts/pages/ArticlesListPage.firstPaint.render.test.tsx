// @vitest-environment jsdom
import { describe, it } from 'vitest'
import i18n from '../../../i18n'
import { expectDefaultColumnsFromTheFirstPaint } from '../../../test/gridFirstPaint'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ArticlesListPage } from './ArticlesListPage'

// KAN-946: the served grid schema used to be the only source of the default columns, so every
// column but the locked ones was hidden until it had answered.
describe('ArticlesListPage', () => {
  it('shows its default columns before the served schema has answered', async () => {
    await expectDefaultColumnsFromTheFirstPaint({
      path: '/v1/dealerships/{dealership_id}/parts/articles',
      schemaPath: /^\/dealerships\/dealership-1\/parts\/articles\/grid-schema$/,
      listPath: /^\/dealerships\/dealership-1\/parts\/articles$/,
      routes: [
        { match: /^\/dealerships\/dealership-1\/parts\/articles$/, handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }) },
      ],
      open: () => void renderWithProviders(<ArticlesListPage />, { route: '/parts/articles' }),
      defaults: [
        i18n.t('parts.articles.columns.name'),
        i18n.t('parts.articles.columns.articleGroup'),
        i18n.t('parts.articles.columns.kind'),
      ],
    })
  })
})
