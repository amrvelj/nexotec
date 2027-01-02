// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { useQuery } from '@tanstack/react-query'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useOverlay } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, readerSession, status, type FakeRoute } from '../../../../test/fakeBackend'
import { contact } from '../../../../test/fixtures'
import type { ContactRead } from '../../../../api/types'
import { ContactDetailContent } from './ContactDetailContent'

// KAN-1331 — a contact opened as an overlay from an offer had its focus in «Rollen», the first
// input on the screen, past every field above it. It opens on the first field, whether the contact
// was already read (the offer's contact card reads it) or is still loading.

function install(overrides: Partial<ContactRead>, writableCapabilities?: string[], session?: FakeRoute, extra: FakeRoute[] = []) {
  const list = () => ({ items: [], nextCursor: null })
  installFakeBackend([
    ...extra,
    ...(session ? [session] : []),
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

// KAN-1920 — the address editor and the external IDs' add row did not claim Escape either: inside the
// overlay the key closed the whole contact and the typed address was gone without a question.
describe('Escape in the address editor and the external IDs inside the overlay (KAN-1920)', () => {
  async function openOverlay(session?: FakeRoute, extra: FakeRoute[] = []) {
    install({ contactType: 'individual' as const, address: null }, undefined, session, extra)
    const user = userEvent.setup()
    renderWithProviders(<Host read={false} />)
    await user.click(await screen.findByRole('button', { name: 'open' }))
    return { user, layer: await screen.findByRole('dialog') }
  }

  it('the address editor closes, the overlay stays', async () => {
    const { user, layer } = await openOverlay()
    await user.click(await within(layer).findByRole('button', { name: field('address') }))
    const street = await within(layer).findByRole('textbox', { name: i18n.t('contactDetail.overview.addressForm.street') })
    await user.type(street, 'Bahnhofstrasse')
    await user.keyboard('{Escape}')

    await waitFor(() =>
      expect(within(layer).queryByRole('textbox', { name: i18n.t('contactDetail.overview.addressForm.street') })).toBeNull(),
    )
    expect(screen.getByRole('dialog')).toBe(layer)
  })

  it('keeps the address editor while its save is on its way, so a refusal is seen', async () => {
    let refuse: (value: unknown) => void = () => {}
    const pending = new Promise((resolve) => { refuse = resolve })
    const { user, layer } = await openOverlay(undefined, [
      { method: 'POST', match: /^\/contacts\/c1\/addresses$/, handler: () => pending },
    ])
    await user.click(await within(layer).findByRole('button', { name: field('address') }))
    const street = await within(layer).findByRole('textbox', { name: i18n.t('contactDetail.overview.addressForm.street') })
    await user.type(street, 'Bahnhofstrasse')
    await user.click(within(layer).getByRole('button', { name: i18n.t('contactDetail.overview.addressForm.save') }))
    await user.click(street)
    await user.keyboard('{Escape}')

    expect(within(layer).getByRole('textbox', { name: i18n.t('contactDetail.overview.addressForm.street') })).toHaveValue('Bahnhofstrasse')
    expect(screen.getByRole('dialog')).toBe(layer)
    refuse(status(422, { error: { code: 'refused', message: 'English for the log.', details: { reason: 'x' } } }))
    expect(await within(layer).findByRole('alert')).toBeInTheDocument()
  })

  it('an open country list closes first and keeps the address editor', async () => {
    const { user, layer } = await openOverlay()
    await user.click(await within(layer).findByRole('button', { name: field('address') }))
    await user.click(await within(layer).findByRole('textbox', { name: i18n.t('contactDetail.overview.addressForm.country') }))
    await screen.findByRole('listbox')
    await user.keyboard('{Escape}')

    await waitFor(() => expect(screen.queryByRole('listbox')).toBeNull())
    expect(within(layer).getByRole('textbox', { name: i18n.t('contactDetail.overview.addressForm.street') })).toBeInTheDocument()
    expect(screen.getByRole('dialog')).toBe(layer)
  })

  it('the external IDs add row closes, the overlay stays', async () => {
    // Only Nexotec staff add an external ID.
    const reader = readerSession({})
    const staff: FakeRoute = {
      ...reader,
      handler: (request) => {
        const session = reader.handler(request) as { user: { accessRoles: string[] } }
        return { ...session, user: { ...session.user, accessRoles: ['platform_admin'] } }
      },
    }
    const { user, layer } = await openOverlay(staff)
    await user.click(await within(layer).findByRole('tab', { name: new RegExp(i18n.t('contactDetail.tabs.externalIds')) }))
    await user.click(await within(layer).findByRole('button', { name: i18n.t('contactDetail.externalIds.add') }))
    await user.type(within(layer).getByRole('textbox', { name: i18n.t('contactDetail.externalIds.systemLabel') }), 'OEM')
    await user.keyboard('{Escape}')

    await waitFor(() =>
      expect(within(layer).queryByRole('textbox', { name: i18n.t('contactDetail.externalIds.systemLabel') })).toBeNull(),
    )
    expect(screen.getByRole('dialog')).toBe(layer)
  })

  it('the phones\' add row closes, the overlay stays', async () => {
    const { user, layer } = await openOverlay()
    await user.click(await within(layer).findByRole('button', { name: new RegExp(i18n.t('contactDetail.contactPoints.addPhone'), 'i') }))
    const number = within(layer).getByRole('textbox', { name: i18n.t('contactDetail.phoneInput.number') })
    await user.type(number, '079')
    await user.keyboard('{Escape}')

    await waitFor(() => expect(within(layer).queryByRole('textbox', { name: i18n.t('contactDetail.phoneInput.number') })).toBeNull())
    expect(screen.getByRole('dialog')).toBe(layer)
  })
})
