// @vitest-environment jsdom
import { describe, it } from 'vitest'
import i18n from '../../../i18n'
import { expectDefaultColumnsFromTheFirstPaint } from '../../../test/gridFirstPaint'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { UsersListPage } from './UsersListPage'

// KAN-946: the served grid schema used to be the only source of the default columns, so every
// column but the locked ones was hidden until it had answered.
describe('UsersListPage', () => {
  it('shows its default columns before the served schema has answered', async () => {
    await expectDefaultColumnsFromTheFirstPaint({
      path: '/v1/dealerships/{dealership_id}/users',
      schemaPath: /^\/dealerships\/dealership-1\/users\/grid-schema$/,
      listPath: /^\/dealerships\/dealership-1\/users$/,
      routes: [
        { match: /^\/dealerships\/dealership-1\/users$/, handler: () => ({ items: [], nextCursor: null }) },
        { match: /^\/dealerships\/dealership-1\/locations$/, handler: () => ({ items: [] }) },
      ],
      open: () => void renderWithProviders(<UsersListPage />, { route: '/administration/users' }),
      defaults: [
        i18n.t('usersAdmin.columns.status'),
        i18n.t('usersAdmin.columns.jobTitle'),
        i18n.t('usersAdmin.columns.lastLogin'),
      ],
    })
  })
})
