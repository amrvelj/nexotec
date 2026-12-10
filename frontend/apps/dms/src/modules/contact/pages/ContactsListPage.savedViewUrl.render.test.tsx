// @vitest-environment jsdom
import { describe, it } from 'vitest'
import type { FilterPredicate } from '@nexotec/ui-kit'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { contact, contactPage } from '../../../test/fixtures'
import { SavedViewUrlProbe, applySavedView, expectViewInUrl, seedSavedView } from '../../../test/savedViewUrl'
import { ContactsListPage } from './ContactsListPage'

// KAN-1107: applying a saved view wrote its sort, then its filters, each with
// react-router's functional setSearchParams — the second built on the params
// of the last render and dropped the first. A URL holding a sort kept it.

const PREDICATE: FilterPredicate = { id: 'p1', fieldId: 'addressCanton', type: 'select', condition: 'is', value: 'BE' }

describe('ContactsListPage — applying a saved view (KAN-1107)', () => {
  it('puts both the view’s sort and its filters into the URL, over a sort the URL already held', async () => {
    seedSavedView('mdm.contacts.list', {
      id: 'v1',
      name: 'Berner nach Ort',
      snapshot: { sort: [{ field: 'addressLocality', direction: 'desc' }], filters: [PREDICATE] },
    })
    installFakeBackend([{ match: /^\/contacts$/, handler: () => contactPage([contact()]) }])
    renderWithProviders(
      <>
        <SavedViewUrlProbe />
        <ContactsListPage />
      </>,
      { route: '/contacts?sort=name:asc' },
    )

    await applySavedView(userEvent.setup(), i18n.t('contactsList.allContactsView'), 'Berner nach Ort')
    await expectViewInUrl('addressLocality:desc', [PREDICATE])
  })
})
