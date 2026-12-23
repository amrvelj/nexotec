// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes, useLocation } from 'react-router-dom'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { contact, contactPage } from '../../../test/fixtures'
import gridSchemas from '../../../api/gridSchemas.json'
import { ContactsListPage } from './ContactsListPage'
import { ContactDetailPage } from './ContactDetailPage'

// WP-6c exit criterion: "the URL reproduces search, filter, sort and tab
// when pasted into a fresh session" — and ADR-056 / FR-UI-06: column
// layout and density are deliberately NOT in the URL. Both halves are
// asserted here so nobody "fixes" the second one later.

function LocationProbe() {
  const location = useLocation()
  return <div data-testid="location-search">{location.search}</div>
}

describe('ContactsListPage — grid state is the URL (ADR-056)', () => {
  it('a pasted URL reproduces search, sort and filter on a fresh mount', async () => {
    const backend = installFakeBackend([
      // KAN-1269: the header shows the URL's sort once the grid schema says the column sorts. Under
      // the full lane's load the schema came after the search box and the test asserted too early;
      // it answers late here on purpose, so the test always walks that path.
      {
        match: /^\/contacts\/grid-schema$/,
        handler: async () => {
          await new Promise((resolve) => setTimeout(resolve, 100))
          return gridSchemas['/v1/contacts']
        },
      },
      {
        match: /^\/contacts$/,
        handler: () => contactPage([contact({ id: 'c1', lastName: 'Aebi' }), contact({ id: 'c2', lastName: 'Zünd' })]),
      },
    ])

    // The filter field id is the column id (§ ADR-058 — filters and columns
    // are one set), sent as a `filter` predicate (KAN-461 PR-2).
    const predicate = { id: 'p1', fieldId: 'addressCanton', type: 'select', condition: 'is', value: 'BE' }
    renderWithProviders(
      <>
        <LocationProbe />
        <ContactsListPage />
      </>,
      {
        route: `/contacts?q=Muster&sort=name:asc&filters=${encodeURIComponent(JSON.stringify([predicate]))}`,
      },
    )

    // Search box is populated straight from the URL.
    expect(await screen.findByDisplayValue('Muster')).toBeInTheDocument()

    // Sort indicator is on the name column (KAN-461 PR-2: it sorts by `name`), once the schema
    // has answered (KAN-1269: waited for, the header is read afresh on each try).
    await waitFor(() =>
      expect(screen.getByRole('columnheader', { name: new RegExp(i18n.t('contactsList.columns.name'), 'i') })).toHaveAttribute(
        'aria-sort',
        'ascending',
      ),
    )

    // The active filter is reflected on «Filter» (the toolbar line, KAN-1206).
    expect(await screen.findByRole('button', { name: i18n.t('common.gridToolbar.filterWithCount', { count: 1 }) })).toBeInTheDocument()

    // And, decisively: the fetch the screen issued carried every piece of
    // that pasted state through to the API.
    // The list's own read, not a tab's count (`limit=1`).
    const listCalls = () => backend.callsTo(/^\/contacts$/, 'GET').filter((c) => c.params.get('limit') !== '1')
    await waitFor(() => expect(listCalls().length).toBeGreaterThan(0))
    const call = listCalls().at(-1)!
    expect(call.params.get('q')).toBe('Muster')
    expect(call.params.get('sort')).toBe('name:asc')
    expect(call.params.getAll('filter')).toEqual(['addressCanton:is:BE'])
  })

  it('column layout and density never enter the URL, and changing density does not touch it', async () => {
    const backend = installFakeBackend([
      { match: /^\/contacts$/, handler: () => contactPage([contact()]) },
    ])

    renderWithProviders(
      <>
        <LocationProbe />
        <ContactsListPage />
      </>,
      { route: '/contacts?q=Muster&sort=lastName:asc' },
    )

    await screen.findByDisplayValue('Muster')
    const searchBefore = screen.getByTestId('location-search').textContent ?? ''
    expect(searchBefore).toContain('q=Muster')
    expect(searchBefore).toContain('sort=lastName')
    for (const forbidden of ['density', 'columns', 'layout', 'pinned', 'width', 'hidden']) {
      expect(searchBefore).not.toContain(forbidden)
    }

    // Change the row height through the real control, «Ansicht» on the toolbar line (KAN-1206).
    await userEvent.click(screen.getByRole('button', { name: i18n.t('common.gridToolbar.view') }))
    await userEvent.click(screen.getByRole('button', { name: i18n.t('common.gridToolbar.compact') }))

    // It persisted to the preference record …
    await waitFor(() => expect(backend.callsTo(/\/me\/preferences\/ui$/, 'PUT').length).toBeGreaterThan(0))
    const put = backend.callsTo(/\/me\/preferences\/ui$/, 'PUT').at(-1)!
    expect((put.body as { density?: string }).density).toBeDefined()

    // … and left the URL exactly as it was.
    expect(screen.getByTestId('location-search').textContent).toBe(searchBefore)
  })

  it('a pasted detail-screen URL restores the open tab', async () => {
    installFakeBackend([
      { match: /^\/contacts\/c1$/, handler: () => contact({ id: 'c1' }) },
      { match: /^\/contacts\/c1\/(phones|emails)$/, handler: () => ({ items: [] }) },
      { match: /^\/contacts\/c1\/(vehicles|external-ids)$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/contacts\/c1\/audit-log$/, handler: () => ({ items: [], nextCursor: null }) },
    ])

    renderWithProviders(
      <Routes>
        <Route path="/contacts/:id" element={<ContactDetailPage />} />
      </Routes>,
      { route: '/contacts/c1?tab=history' },
    )

    const historyTab = await screen.findByRole('tab', { name: new RegExp(i18n.t('contactDetail.tabs.history'), 'i') })
    expect(historyTab).toHaveAttribute('aria-selected', 'true')
  })
})
