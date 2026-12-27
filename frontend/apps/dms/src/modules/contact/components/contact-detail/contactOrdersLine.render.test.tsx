// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, readerSession, status, type FakeRoute } from '../../../../test/fakeBackend'
import { contact } from '../../../../test/fixtures'
import { ContactDetailContent } from './ContactDetailContent'

// KAN-1668, criterion 11: how many workshop orders of this Betrieb the contact has, under the header on
// every tab, for a user who reads workshop orders; nobody else learns even that there is such a line.

const COUNTS = /^\/service-orders\/contact-counts$/

function open(extra: FakeRoute[] = [], embedded = false) {
  const list = () => ({ items: [], nextCursor: null })
  const backend = installFakeBackend([
    ...extra,
    { match: COUNTS, handler: () => [{ contactId: 'c1', open: 1, done: 4 }] },
    { match: /^\/contacts\/c1\/(phones|emails|vehicles|external-ids|audit-log)$/, handler: list },
    { match: /^\/sales\/(offers|contracts)$/, handler: list },
    { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [] }) },
    { match: /^\/contacts\/c1$/, handler: () => contact({ id: 'c1' }) },
  ])
  renderWithProviders(<ContactDetailContent contactId="c1" embedded={embedded} />)
  return backend
}
const tab = (key: string) => screen.findByRole('tab', { name: new RegExp(`^${i18n.t(`contactDetail.tabs.${key}`)}`) })

describe("the workshop orders' line on the contact's page (KAN-1668)", () => {
  it('stands on every tab and says whose numbers they are', async () => {
    const user = userEvent.setup()
    open()
    const words = 'Werkstattaufträge: 1 offen · 4 erledigt · in diesem Betrieb'
    expect((await screen.findByTestId('contact-orders')).textContent).toBe(words)
    for (const key of ['vehicles', 'offersContracts', 'history', 'externalIds', 'overview']) {
      await user.click(await tab(key))
      expect(screen.getByTestId('contact-orders').textContent).toBe(words)
    }
    expect(screen.getByRole('link', { name: '1 offen' }).getAttribute('target')).toBeNull()
  })

  it('in an overlay the numbers open a new tab: the process underneath stays', async () => {
    open([], true)
    await screen.findByTestId('contact-orders')
    expect(screen.getByRole('link', { name: '1 offen' }).getAttribute('target')).toBe('_blank')
  })

  it('a user without the right to read workshop orders gets no line, and the numbers are not asked for', async () => {
    const backend = open([readerSession({ workshop: null })])
    await tab('overview')
    await waitFor(() => expect(backend.callsTo(/^\/contacts\/c1\/audit-log$/, 'GET').length).toBeGreaterThan(0))
    expect(screen.queryByTestId('contact-orders')).toBeNull()
    expect(screen.queryByText(/Werkstattauftr/)).toBeNull()
    expect(backend.callsTo(COUNTS, 'GET')).toEqual([])
  })

  it('a refusal by the server leaves no trace on the page', async () => {
    const backend = open([{ match: COUNTS, handler: () => status(403, { error: { code: 'forbidden', message: 'x' } }) }])
    await tab('overview')
    await waitFor(() => expect(backend.callsTo(COUNTS, 'GET')).toHaveLength(1))
    expect(screen.queryByText(/Werkstattauftr/)).toBeNull()
    expect(screen.queryByRole('alert')).toBeNull()
  })
})
