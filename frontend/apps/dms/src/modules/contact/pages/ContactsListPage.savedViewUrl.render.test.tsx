// @vitest-environment jsdom
import { describe, it } from 'vitest'
import type { FilterPredicate } from '@nexotec/ui-kit'
import userEvent from '@testing-library/user-event'
import { screen } from '@testing-library/react'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { contact, contactPage } from '../../../test/fixtures'
import { SavedViewUrlProbe, expectViewInUrl, seedSavedView } from '../../../test/savedViewUrl'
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

    // KAN-1206: an own view is a tab on the toolbar line.
    await userEvent.setup().click(await screen.findByRole('button', { name: /^Berner nach Ort/ }))
    await expectViewInUrl('addressLocality:desc', [PREDICATE])
  })
})
