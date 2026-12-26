// @vitest-environment jsdom
import { describe, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import i18n from '../../../i18n'
import { expectDefaultColumnsFromTheFirstPaint } from '../../../test/gridFirstPaint'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ARTICLES_PATH, GRID_SCHEMA_PATH } from '../test/articleFixtures'
import { SupplierDetailPage } from './SupplierDetailPage'

// KAN-946: the served grid schema used to be the only source of the default columns, so every
// column but the locked ones was hidden until it had answered. T15's «Artikel» shares T2's columns.
const SUPPLIER = {
  contactId: 'contact-9', name: 'Teile Muster AG', isSupplier: true, accountNumber: null, shopUrl: null, orderEmail: null,
  deliveryTimes: null, orderCutoff: null, returnDays: null, oldPartsReturnDays: null, version: 1,
}

describe('SupplierDetailPage «Artikel»', () => {
  it('shows its default columns before the served schema has answered', async () => {
    await expectDefaultColumnsFromTheFirstPaint({
      path: '/v1/dealerships/{dealership_id}/parts/articles',
      schemaPath: GRID_SCHEMA_PATH,
      listPath: ARTICLES_PATH,
      routes: [
        { match: /^\/dealerships\/dealership-1\/parts\/suppliers\/contact-9$/, handler: () => SUPPLIER },
        { match: ARTICLES_PATH, handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }) },
      ],
      open: () =>
        void renderWithProviders(
          <Routes>
            <Route path="/parts/suppliers/:contactId" element={<SupplierDetailPage />} />
          </Routes>,
          { route: '/parts/suppliers/contact-9?tab=articles' },
        ),
      defaults: [i18n.t('parts.articles.columns.name'), i18n.t('parts.articles.columns.articleGroup'), i18n.t('parts.articles.columns.kind')],
    })
  })
})
