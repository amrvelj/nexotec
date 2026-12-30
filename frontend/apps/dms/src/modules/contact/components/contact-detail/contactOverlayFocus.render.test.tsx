// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { useQuery } from '@tanstack/react-query'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useOverlay } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, readerSession } from '../../../../test/fakeBackend'
import { contact } from '../../../../test/fixtures'
import type { ContactRead } from '../../../../api/types'
import { ContactDetailContent } from './ContactDetailContent'

// KAN-1331 — a contact opened as an overlay from an offer had its focus in «Rollen», the first
// input on the screen, past every field above it. It opens on the first field, whether the contact
// was already read (the offer's contact card reads it) or is still loading.

function install(overrides: Partial<ContactRead>, writableCapabilities?: string[]) {
  const list = () => ({ items: [], nextCursor: null })
  installFakeBackend([
    ...(writableCapabilities ? [readerSession({}, { writableCapabilities })] : []),
    { match: /^\/contacts\/c1\/(phones|emails|vehicles|external-ids|audit-log)$/, handler: list },
    { match: /^\/sales\/(offers|contracts)$/, handler: list },
    { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [] }) },
    { match: /^\/contacts\/c1$/, handler: () => contact({ id: 'c1', ...overrides }) },
  ])
}

function Host({ read }: { read: boolean }) {
  const overlay = useOverlay()
  const query = useQuery({ queryKey: ['contact', 'c1'], queryFn: () => api.get<ContactRead>('/contacts/c1'), enabled: read })
  return (
    <button type="button" onClick={() => overlay.push({ key: 'contact', content: <ContactDetailContent contactId="c1" embedded /> })}>
      {read && !query.data ? 'reading' : 'open'}
    </button>
  )
}

const field = (key: string) =>
  i18n.t('common.editField', { field: i18n.t(`contactDetail.overview.fields.${key}`) })

describe('a contact opened as an overlay (KAN-1331)', () => {
  it.each([
    ['an individual already read', true, { contactType: 'individual' as const }, 'salutation'],
    ['an individual still loading', false, { contactType: 'individual' as const }, 'salutation'],
    ['a business already read', true, { contactType: 'business' as const, companyName: 'Garage Muster AG' }, 'companyName'],
  ])('%s opens on its first field, not in «Rollen»', async (_label, read, overrides, first) => {
    install(overrides)
    const user = userEvent.setup()
    renderWithProviders(<Host read={read} />)
    await user.click(await screen.findByRole('button', { name: 'open' }))

    const layer = await screen.findByRole('dialog')
    const firstField = await within(layer).findByRole('button', { name: field(first) })
    await waitFor(() => expect(firstField).toHaveFocus())
    // The roles' input stands further down, on the same screen.
    expect(within(layer).getByRole('textbox', { name: i18n.t('contactDetail.overview.fields.roles') })).not.toHaveFocus()
  })

  // KAN-1649: nothing to edit, so no field to stand in — never left on the covered button behind.
  it.each([true, false])('for a role that may not write contacts it opens on its tab (already read: %s)', async (read) => {
    install({ contactType: 'individual' as const }, [])
    const user = userEvent.setup()
    renderWithProviders(<Host read={read} />)
    await user.click(await screen.findByRole('button', { name: 'open' }))

    const layer = await screen.findByRole('dialog')
    const tab = await within(layer).findByRole('tab', { name: i18n.t('contactDetail.tabs.overview') })
    await waitFor(() => expect(tab).toHaveFocus())
    expect(layer.querySelector('[data-inline-editable]')).toBeNull()
  })
})

// KAN-1825 — Escape in the website and notes editors closed the whole contact overlay (pushed by the
// offer workspace and the contract page): the editors did not claim the key, as the kit's
// InlineEditField does. It closes the editor now, and the overlay stays.
describe('Escape in a contact editor inside the overlay (KAN-1825)', () => {
  it.each([
    ['website', 'textbox', { website: null }],
    ['notes', 'textbox', { notes: null }],
  ] as const)('the %s editor closes, the overlay stays', async (key, role, overrides) => {
    install({ contactType: 'individual' as const, ...overrides })
    const user = userEvent.setup()
    renderWithProviders(<Host read={false} />)
    await user.click(await screen.findByRole('button', { name: 'open' }))
    const layer = await screen.findByRole('dialog')

    await user.click(await within(layer).findByRole('button', { name: field(key) }))
    const editor = await within(layer).findByRole(role, { name: i18n.t(`contactDetail.overview.fields.${key}`) })
    await user.type(editor, 'x')
    await user.keyboard('{Escape}')

    await waitFor(() =>
      expect(within(layer).queryByRole(role, { name: i18n.t(`contactDetail.overview.fields.${key}`) })).toBeNull(),
    )
    expect(screen.getByRole('dialog')).toBe(layer)
  })
})
