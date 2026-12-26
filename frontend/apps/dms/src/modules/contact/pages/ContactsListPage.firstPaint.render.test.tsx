// @vitest-environment jsdom
import { describe, it } from 'vitest'
import i18n from '../../../i18n'
import { expectDefaultColumnsFromTheFirstPaint } from '../../../test/gridFirstPaint'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ContactsListPage } from './ContactsListPage'

// KAN-946: the served grid schema used to be the only source of the default columns, so every
// column but the locked ones was hidden until it had answered.
describe('ContactsListPage', () => {
  it('shows its default columns before the served schema has answered', async () => {
    await expectDefaultColumnsFromTheFirstPaint({
      path: '/v1/contacts',
      schemaPath: /^\/contacts\/grid-schema$/,
      listPath: /^\/contacts$/,
      routes: [
        { match: /^\/contacts$/, handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }) },
      ],
      open: () => void renderWithProviders(<ContactsListPage />, { route: '/contacts' }),
      defaults: [
        i18n.t('contactsList.columns.phone'),
        i18n.t('contactsList.columns.email'),
        i18n.t('contactsList.columns.addressLocality'),
      ],
    })
  })
})
