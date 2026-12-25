// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { contact } from '../../../../test/fixtures'
import type { ContactRead } from '../../../../api/types'
import { ContactDetailPage } from '../../pages/ContactDetailPage'
import { ContactCreateFlow } from '../ContactCreateFlow'
import { buildContactRowMenu } from '../contactRowMenu'
import { applyContactFilters } from '../../contactOptions'

// KAN-464 PR-1 — a contact holds roles (Kunde, Lieferant). Q1 (Anto,
// 2026-11-14, A): status, advisor and credit block are the customer role's;
// a contact without it shows none of them, only do-not-contact.

function routes(overrides: Partial<ContactRead> = {}) {
  return [
    { match: /^\/contacts\/c1\/phones$/, handler: () => ({ items: [] }) },
    { match: /^\/contacts\/c1\/emails$/, handler: () => ({ items: [] }) },
    { match: /^\/contacts\/c1\/vehicles$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/contacts\/c1\/external-ids$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/contacts\/c1\/audit-log$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/sales\/offers$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/sales\/contracts$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [{ id: 'user-7', label: 'Rey Ortiz' }] }) },
    { match: /^\/contacts\/c1$/, handler: () => contact({ id: 'c1', ...overrides }) },
  ]
}

function renderDetail() {
  renderWithProviders(
    <Routes>
      <Route path="/contacts/:id" element={<ContactDetailPage />} />
    </Routes>,
    { route: '/contacts/c1' },
  )
}

const role = (code: string) => i18n.t(`contactEnums.role.${code}`)
const lifecycle = (code: string) => i18n.t(`contactEnums.lifecycleStatus.${code}`)

describe('the 360 shows the contact roles (KAN-464)', () => {
  it('a customer shows its role badge, its status and its advisor', async () => {
    installFakeBackend(routes({ roles: ['customer'], lifecycleStatus: 'active', advisorId: 'user-7', advisorLabel: 'Rey Ortiz' }))
    renderDetail()
    await screen.findAllByText(i18n.t('contactDetail.overview.cards.relationship'))
    expect(screen.getAllByText(role('customer')).length).toBeGreaterThan(0)
    expect(screen.getAllByText(lifecycle('active')).length).toBeGreaterThan(0)
    expect(screen.getAllByText(i18n.t('contactDetail.overview.fields.advisor')).length).toBeGreaterThan(0)
    expect(screen.queryByText(i18n.t('contactDetail.overview.customerRoleFieldsHint'))).toBeNull()
  })

  it('a supplier-only contact shows no status, no advisor — only do-not-contact', async () => {
    installFakeBackend(routes({ roles: ['supplier'], lifecycleStatus: 'active', advisorId: null, advisorLabel: null }))
    renderDetail()
    await screen.findAllByText(i18n.t('contactDetail.overview.cards.relationship'))
    expect(screen.getAllByText(role('supplier')).length).toBeGreaterThan(0)
    // «Aktiv» is the stored neutral value, not a status of this contact.
    expect(screen.queryByText(lifecycle('active'))).toBeNull()
    expect(screen.queryByText(i18n.t('contactDetail.overview.fields.advisor'))).toBeNull()
    expect(screen.getByText(i18n.t('contactDetail.overview.customerRoleFieldsHint'))).toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: lifecycle('do_not_contact') })).not.toBeChecked()
  })

  it('a supplier marked do-not-contact shows it in the header', async () => {
    installFakeBackend(routes({ roles: ['supplier'], lifecycleStatus: 'do_not_contact' }))
    renderDetail()
    await screen.findAllByText(i18n.t('contactDetail.overview.cards.relationship'))
    expect(screen.getAllByText(lifecycle('do_not_contact')).length).toBeGreaterThan(0)
  })
})

describe('taking the customer role away is confirmed first (KAN-464)', () => {
  it('opens a confirmation and sends the PATCH only after it', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([
      ...routes({ roles: ['customer', 'supplier'], lifecycleStatus: 'active' }),
      { method: 'PATCH', match: /^\/contacts\/c1$/, handler: (req) => contact({ id: 'c1', ...(req.body as object) }) },
    ])
    renderDetail()
    await screen.findAllByText(i18n.t('contactDetail.overview.cards.relationship'))
    await user.click(screen.getByRole('textbox', { name: i18n.t('contactDetail.overview.fields.roles') }))
    const listbox = await screen.findByRole('listbox')
    await user.click(within(listbox).getByRole('option', { name: role('customer') }))

    const dialog = await screen.findByRole('dialog', { name: i18n.t('contactDetail.overview.removeCustomerRole.title') })
    expect(backend.callsTo(/^\/contacts\/c1$/, 'PATCH')).toHaveLength(0)
    await user.click(within(dialog).getByRole('button', { name: i18n.t('contactDetail.overview.removeCustomerRole.confirm') }))
    await waitFor(() => expect(backend.callsTo(/^\/contacts\/c1$/, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(/^\/contacts\/c1$/, 'PATCH')[0].body).toEqual({ roles: ['supplier'] })
  })
})

describe('the row menu offers a credit block only to the customer role (KAN-464)', () => {
  const t = (key: string) => key
  const handlers = {
    onNewOffer: vi.fn(),
    onNewContract: vi.fn(),
    onCopyContactNumber: vi.fn(),
    onToggleDoNotContact: vi.fn(),
    onManageCreditBlock: vi.fn(),
    onManageBlock: vi.fn(),
  }
  const labels = (c: Parameters<typeof buildContactRowMenu>[1]) =>
    (buildContactRowMenu(t, c, handlers).overflow.edit ?? []).map((a) => a.label)
  const base = { lifecycleStatus: 'active' as const, creditBlock: false, creditBlockReason: null, blocked: false }

  it('a supplier is offered none; a customer and a standing block are', () => {
    expect(labels({ ...base, roles: ['supplier'] })).not.toContain('contactRowMenu.setCreditBlock')
    expect(labels({ ...base, roles: ['customer', 'supplier'] })).toContain('contactRowMenu.setCreditBlock')
    expect(labels({ ...base, creditBlock: true, roles: ['supplier'] })).toContain('contactRowMenu.removeCreditBlock')
  })

  it('«Gesperrt» the same way (KAN-810)', () => {
    expect(labels({ ...base, roles: ['supplier'] })).not.toContain('contactRowMenu.setBlock')
    expect(labels({ ...base, roles: ['customer', 'supplier'] })).toContain('contactRowMenu.setBlock')
    expect(labels({ ...base, blocked: true, roles: ['supplier'] })).toContain('contactRowMenu.removeBlock')
  })
})

describe('the list sends the role filter (KAN-464)', () => {
  it('«ist» and «ist nicht» are the roles field\'s predicates (KAN-461 PR-2)', () => {
    const fields = [{ id: 'roles', label: 'Rollen', type: 'select' as const, options: [], conditions: ['is' as const, 'isNot' as const] }]
    const params = new URLSearchParams()
    applyContactFilters(
      params,
      [
        { id: 'a', fieldId: 'roles', type: 'select', condition: 'is', value: 'supplier' },
        { id: 'b', fieldId: 'roles', type: 'select', condition: 'isNot', value: 'customer' },
      ],
      fields,
    )
    expect(params.getAll('filter')).toEqual(['roles:is:supplier', 'roles:isNot:customer'])
  })
})

describe('creating a contact asks for its roles (KAN-464)', () => {
  it('a new contact is a customer unless the user chooses otherwise, and a supplier-only one sends no status', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([
      { match: /^\/contacts\/duplicate-check$/, handler: () => ({ items: [], nextCursor: null }) },
      { method: 'POST', match: /^\/contacts$/, handler: (req) => ({ id: 'new-1', ...(req.body as object) }) },
    ])
    const created = vi.fn()
    const { container } = renderWithProviders(<ContactCreateFlow onSuccess={created} onCancel={() => {}} />)
    await screen.findByText(i18n.t('contactDetail.contactPoints.phoneNumbers'))
    // The status is one of «Weitere Angaben» (KAN-1308).
    await user.click(screen.getByRole('button', { name: i18n.t('contactCreate.moreDetails') }))
    expect(screen.getByRole('textbox', { name: i18n.t('contactCreate.fields.lifecycleStatus') })).toBeVisible()

    // Swap the customer role for the supplier role.
    const rolesInput = screen.getByRole('textbox', { name: i18n.t('contactCreate.fields.roles') })
    await user.click(rolesInput)
    const listbox = await screen.findByRole('listbox')
    await user.click(within(listbox).getByRole('option', { name: role('supplier') }))
    await user.click(within(listbox).getByRole('option', { name: role('customer') }))
    await waitFor(() => expect(screen.queryByText(i18n.t('contactCreate.fields.lifecycleStatus'))).toBeNull())

    await user.type(container.querySelector<HTMLInputElement>('input[data-path="firstName"]')!, 'Anna')
    await user.type(container.querySelector<HTMLInputElement>('input[data-path="lastName"]')!, 'Muster')
    await user.click(screen.getByRole('button', { name: new RegExp(i18n.t('contactDetail.contactPoints.addEmail'), 'i') }))
    await user.type(container.querySelector<HTMLInputElement>('input[type="email"]')!, 'anna@example.ch')
    await user.click(screen.getByRole('button', { name: i18n.t('contactDetail.contactPoints.save') }))
    await user.click(screen.getByRole('button', { name: i18n.t('contactCreate.actions.submit') }))

    await waitFor(() => expect(created).toHaveBeenCalledTimes(1))
    const body = backend.callsTo(/^\/contacts$/, 'POST')[0].body as Record<string, unknown>
    expect(body.roles).toEqual(['supplier'])
    expect(body).not.toHaveProperty('lifecycleStatus')
  })
})

// KAN-465: the car page's purchase opens the one create dialog with the supplier role preset.
describe('a create that presets its roles (KAN-465)', () => {
  it('starts with the preset roles and sends them, so a new supplier has no status', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([
      { match: /^\/contacts\/duplicate-check$/, handler: () => ({ items: [], nextCursor: null }) },
      { method: 'POST', match: /^\/contacts$/, handler: (req) => ({ id: 'new-1', ...(req.body as object) }) },
    ])
    const created = vi.fn()
    const { container } = renderWithProviders(
      <ContactCreateFlow onSuccess={created} onCancel={() => {}} initialRoles={['supplier']} />,
    )
    await screen.findByText(i18n.t('contactDetail.contactPoints.phoneNumbers'))
    await user.click(screen.getByRole('button', { name: i18n.t('contactCreate.moreDetails') }))
    expect(screen.queryByText(i18n.t('contactCreate.fields.lifecycleStatus'))).toBeNull()

    await user.type(container.querySelector<HTMLInputElement>('input[data-path="firstName"]')!, 'Hans')
    await user.type(container.querySelector<HTMLInputElement>('input[data-path="lastName"]')!, 'Muster')
    await user.click(screen.getByRole('button', { name: new RegExp(i18n.t('contactDetail.contactPoints.addEmail'), 'i') }))
    await user.type(container.querySelector<HTMLInputElement>('input[type="email"]')!, 'hans@example.ch')
    await user.click(screen.getByRole('button', { name: i18n.t('contactDetail.contactPoints.save') }))
    await user.click(screen.getByRole('button', { name: i18n.t('contactCreate.actions.submit') }))

    await waitFor(() => expect(created).toHaveBeenCalledTimes(1))
    expect((backend.callsTo(/^\/contacts$/, 'POST')[0].body as Record<string, unknown>).roles).toEqual(['supplier'])
  })
})

// KAN-1280 (ADR-380 (4); Anto, 2026-12-21, A): a contact may hold no role.
describe('a contact may hold no role (KAN-1280)', () => {
  it('taking the last role away sends roles []', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([
      ...routes({ roles: ['supplier'], lifecycleStatus: 'active' }),
      { method: 'PATCH', match: /^\/contacts\/c1$/, handler: (req) => contact({ id: 'c1', ...(req.body as object) }) },
    ])
    renderDetail()
    await screen.findAllByText(i18n.t('contactDetail.overview.cards.relationship'))
    await user.click(screen.getByRole('textbox', { name: i18n.t('contactDetail.overview.fields.roles') }))
    const listbox = await screen.findByRole('listbox')
    await user.click(within(listbox).getByRole('option', { name: role('supplier') }))
    await waitFor(() => expect(backend.callsTo(/^\/contacts\/c1$/, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(/^\/contacts\/c1$/, 'PATCH')[0].body).toEqual({ roles: [] })
  })

  it('a new contact can be created with no role, and sends no status', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([
      { match: /^\/contacts\/duplicate-check$/, handler: () => ({ items: [], nextCursor: null }) },
      { method: 'POST', match: /^\/contacts$/, handler: (req) => ({ id: 'new-1', ...(req.body as object) }) },
    ])
    const created = vi.fn()
    const { container } = renderWithProviders(<ContactCreateFlow onSuccess={created} onCancel={() => {}} />)
    await screen.findByText(i18n.t('contactDetail.contactPoints.phoneNumbers'))
    await user.click(screen.getByRole('button', { name: i18n.t('contactCreate.moreDetails') }))
    expect(screen.getByRole('textbox', { name: i18n.t('contactCreate.fields.lifecycleStatus') })).toBeVisible()

    // Untake the preset customer role: the contact then holds none.
    await user.click(screen.getByRole('textbox', { name: i18n.t('contactCreate.fields.roles') }))
    const listbox = await screen.findByRole('listbox')
    await user.click(within(listbox).getByRole('option', { name: role('customer') }))
    await waitFor(() => expect(screen.queryByText(i18n.t('contactCreate.fields.lifecycleStatus'))).toBeNull())

    await user.type(container.querySelector<HTMLInputElement>('input[data-path="firstName"]')!, 'Peter')
    await user.type(container.querySelector<HTMLInputElement>('input[data-path="lastName"]')!, 'Privat')
    await user.click(screen.getByRole('button', { name: new RegExp(i18n.t('contactDetail.contactPoints.addEmail'), 'i') }))
    await user.type(container.querySelector<HTMLInputElement>('input[type="email"]')!, 'peter@example.ch')
    await user.click(screen.getByRole('button', { name: i18n.t('contactDetail.contactPoints.save') }))
    await user.click(screen.getByRole('button', { name: i18n.t('contactCreate.actions.submit') }))

    await waitFor(() => expect(created).toHaveBeenCalledTimes(1))
    const body = backend.callsTo(/^\/contacts$/, 'POST')[0].body as Record<string, unknown>
    expect(body.roles).toEqual([])
    expect(body).not.toHaveProperty('lifecycleStatus')
  })

  // KAN-1262: the purchase presets the roles by the type chosen at the top of the form.
  it.each([
    ['individual', [] as string[]],
    ['business', ['supplier']],
  ] as const)('a preset by type gives a new %s contact %j, unless the user changes it', async (type, expected) => {
    const user = userEvent.setup()
    const backend = installFakeBackend([
      { match: /^\/contacts\/duplicate-check$/, handler: () => ({ items: [], nextCursor: null }) },
      { method: 'POST', match: /^\/contacts$/, handler: (req) => ({ id: 'new-1', ...(req.body as object) }) },
    ])
    const created = vi.fn()
    const { container } = renderWithProviders(
      <ContactCreateFlow
        onSuccess={created}
        onCancel={() => {}}
        initialRoles={(contactType) => (contactType === 'business' ? ['supplier'] : [])}
      />,
    )
    await user.click(screen.getByRole('radio', { name: i18n.t(`contactCreate.type.${type}.label`) }))
    await screen.findByText(i18n.t('contactDetail.contactPoints.phoneNumbers'))

    if (type === 'individual') {
      await user.type(container.querySelector<HTMLInputElement>('input[data-path="firstName"]')!, 'Peter')
      await user.type(container.querySelector<HTMLInputElement>('input[data-path="lastName"]')!, 'Graf')
    } else {
      await user.type(container.querySelector<HTMLInputElement>('input[data-path="companyName"]')!, 'Auto Zentrum Aarau AG')
    }
    await user.click(screen.getByRole('button', { name: new RegExp(i18n.t('contactDetail.contactPoints.addEmail'), 'i') }))
    await user.type(container.querySelector<HTMLInputElement>('input[type="email"]')!, 'verkauf@example.ch')
    await user.click(screen.getByRole('button', { name: i18n.t('contactDetail.contactPoints.save') }))
    await user.click(screen.getByRole('button', { name: i18n.t('contactCreate.actions.submit') }))

    await waitFor(() => expect(created).toHaveBeenCalledTimes(1))
    const body = backend.callsTo(/^\/contacts$/, 'POST')[0].body as Record<string, unknown>
    expect(body.contactType).toBe(type)
    expect(body.roles).toEqual(expected)
  })

  it('«Ohne Rolle» is the role filter\'s third value, in every language', async () => {
    for (const lng of ['de', 'fr', 'it', 'en']) {
      await i18n.loadLanguages(lng)
      const label = i18n.getFixedT(lng)('contactEnums.role.none')
      expect(label).not.toBe('contactEnums.role.none')
    }
    expect(i18n.getFixedT('de')('contactEnums.role.none')).toBe('Ohne Rolle')
  })
})
