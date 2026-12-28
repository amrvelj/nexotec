// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_GATED_CAPABILITIES, installFakeBackend, readerSession } from '../../../test/fakeBackend'
import { contact, contactPage } from '../../../test/fixtures'
import { ContactsListPage } from './ContactsListPage'

// KAN-1649 — the contact list offers «Neuer Kontakt» and the rows' writes only with `contacts`.

vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize()
    return {
      getVirtualItems: () => Array.from({ length: count }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
    }
  },
}))

function render(writableCapabilities: string[], rows = [contact({ id: 'c1', contactNumber: 'K-1001' })]) {
  installFakeBackend([
    readerSession({}, { writableCapabilities }),
    { match: /^\/contacts$/, handler: () => contactPage(rows) },
  ])
  renderWithProviders(<ContactsListPage />, { route: '/contacts' })
}

async function rowMenu() {
  await userEvent.setup().click(await screen.findByRole('button', { name: i18n.t('common.rowActionsLabel') }))
  return within(await screen.findByRole('menu')).getAllByRole('menuitem').map((item) => item.textContent)
}
const reads = () => [
  i18n.t('contactsList.rowActions.open'),
  i18n.t('common.rowMenuLink.openInNewTab'),
  i18n.t('common.rowMenuLink.copyLink'),
  i18n.t('contactRowMenu.copyContactNumber'),
]
const newContact = () => screen.queryAllByRole('button', { name: i18n.t('contactsList.newContact') })

afterEach(() => cleanup())

describe('the contact list by right (KAN-1649)', () => {
  it('without `contacts`: a row opens and copies, and no contact is created', async () => {
    render([])
    expect(await rowMenu()).toEqual(reads())
    expect(newContact()).toEqual([])
  })

  it('without `contacts` an empty list offers none either', async () => {
    render([], [])
    await screen.findByText(i18n.t('contactsList.emptyState.title'))
    expect(newContact()).toEqual([])
  })

  it('with every right as before', async () => {
    render(ALL_GATED_CAPABILITIES)
    const items = await rowMenu()
    expect(items).toContain(i18n.t('contactRowMenu.setDoNotContact'))
    expect(items).toContain(i18n.t('contactRowMenu.setCreditBlock'))
    expect(newContact()).toHaveLength(1)
  })

  it('with `sales_offers` alone a row starts an offer and changes nothing of the contact', async () => {
    render(['sales_offers'])
    const items = await rowMenu()
    expect(items).toContain(i18n.t('contactRowMenu.newOffer'))
    expect(items).toHaveLength(reads().length + 1)
    expect(newContact()).toEqual([])
  })
})
