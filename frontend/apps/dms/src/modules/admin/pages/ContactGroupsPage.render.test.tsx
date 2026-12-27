// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { act, cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status, type FakeRequest, type FakeRoute } from '../../../test/fakeBackend'
import { ContactGroupsPage } from './ContactGroupsPage'

// KAN-466 — Dealer Administration › Kontaktgruppen: the platform's list, one
// switch per group for the Betrieb; any role reads, the manager switches; a
// group Nexotec withdrew cannot be switched on.

const contactGroup = (valueCode: string, labelDe: string, overrides: Record<string, unknown> = {}) => ({
  valueCode,
  labelDe,
  labelFr: `${labelDe} (fr)`,
  labelIt: `${labelDe} (it)`,
  labelEn: `${labelDe} (en)`,
  sortOrder: 0,
  active: true,
  enabled: false,
  ...overrides,
})

const GROUPS = [
  contactGroup('private', 'Privat', { enabled: true }),
  contactGroup('fleet', 'Flotte'),
  contactGroup('insurer', 'Versicherung', { active: false }),
]

function install(extra: FakeRoute[] = []) {
  return installFakeBackend([
    ...extra,
    { method: 'GET', match: /^\/dealerships\/dealership-1\/contact-groups$/, handler: () => ({ items: GROUPS }) },
  ])
}

afterEach(() => {
  cleanup()
})

const row = (name: string) =>
  within(screen.getByRole('table', { name: i18n.t('contactGroups.title') })).getByRole('row', {
    name: (n) => n.startsWith(name),
  })

describe('ContactGroupsPage (KAN-466)', () => {
  it('lists every group with its state and says what switching off does', async () => {
    install()
    renderWithProviders(<ContactGroupsPage />, { route: '/administration/business/contact-groups' })
    await screen.findByRole('table', { name: i18n.t('contactGroups.title') })
    expect(within(row('Privat')).getByText(i18n.t('contactGroups.status.on'))).toBeInTheDocument()
    expect(within(row('Flotte')).getByText(i18n.t('contactGroups.status.off'))).toBeInTheDocument()
    expect(within(row('Versicherung')).getByText(i18n.t('contactGroups.status.inactive'))).toBeInTheDocument()
    expect(screen.getByText(i18n.t('contactGroups.offNotice'))).toBeInTheDocument()
    // A withdrawn group cannot be switched on.
    expect(within(row('Versicherung')).getByRole('switch')).toBeDisabled()
  })

  it('the manager switches a group on through the PUT', async () => {
    const user = userEvent.setup()
    const backend = install([
      {
        method: 'PUT',
        match: /^\/dealerships\/dealership-1\/contact-groups\/fleet$/,
        handler: (req: FakeRequest) => contactGroup('fleet', 'Flotte', { enabled: (req.body as { enabled: boolean }).enabled }),
      },
    ])
    renderWithProviders(<ContactGroupsPage />, { route: '/administration/business/contact-groups' })
    await screen.findByRole('table', { name: i18n.t('contactGroups.title') })
    await user.click(within(row('Flotte')).getByRole('switch', { name: i18n.t('contactGroups.switchLabel', { group: 'Flotte' }) }))
    await waitFor(() => expect(within(row('Flotte')).getByText(i18n.t('contactGroups.status.on'))).toBeInTheDocument())
    const puts = backend.callsTo(/\/contact-groups\/fleet$/, 'PUT')
    expect(puts).toHaveLength(1)
    expect(puts[0].body).toEqual({ enabled: true })
  })

  // KAN-910: a browser takes the focus off a disabled control, so the switch is not disabled while it saves.
  it('keeps the focus on the switch while and after it saves; another group is not held up', async () => {
    const user = userEvent.setup()
    const answers: Array<() => void> = []
    const backend = install([
      {
        method: 'PUT',
        match: /\/contact-groups\/(fleet|private)$/,
        handler: async (req: FakeRequest) => {
          await new Promise<void>((resolve) => answers.push(resolve))
          const [code, name] = req.pathname.endsWith('fleet') ? ['fleet', 'Flotte'] : ['private', 'Privat']
          return contactGroup(code, name, { enabled: (req.body as { enabled: boolean }).enabled })
        },
      },
    ])
    renderWithProviders(<ContactGroupsPage />, { route: '/administration/business/contact-groups' })
    await screen.findByRole('table', { name: i18n.t('contactGroups.title') })
    const fleet = within(row('Flotte')).getByRole('switch')
    fleet.focus()
    await user.keyboard(' ')
    await waitFor(() => expect(answers).toHaveLength(1))
    expect(fleet).toBeEnabled()
    expect(fleet).toHaveFocus()
    // Pressed again before the answer: the group's own save is still out, nothing more is sent for it.
    await user.keyboard(' ')
    await user.click(within(row('Privat')).getByRole('switch'))
    await waitFor(() => expect(answers).toHaveLength(2))
    expect(backend.callsTo(/\/contact-groups\//, 'PUT').map((call) => call.body)).toEqual([{ enabled: true }, { enabled: false }])

    fleet.focus()
    answers.forEach((answer) => answer())
    await waitFor(() => expect(fleet).not.toHaveAttribute('aria-busy'))
    await waitFor(() => expect(within(row('Privat')).getByRole('switch')).not.toHaveAttribute('aria-busy'))
    expect(fleet).toBeChecked()
    expect(within(row('Privat')).getByRole('switch')).not.toBeChecked()
    expect(fleet).toBeEnabled()
    expect(fleet).toHaveFocus()
  })

  // On a slow network a pressed switch showed nothing until the answer came.
  it('shows the wished state while the save is out, also when the list is read again meanwhile, and falls back on a refusal', async () => {
    const user = userEvent.setup()
    let answer = () => {}
    let stored = false
    let refuse = false
    install([
      { method: 'GET', match: /\/contact-groups$/, handler: () => ({ items: GROUPS.map((group) => (group.valueCode === 'fleet' ? { ...group, enabled: stored } : group)) }) },
      {
        method: 'PUT',
        match: /\/contact-groups\/fleet$/,
        handler: async (req: FakeRequest) => {
          const { enabled } = req.body as { enabled: boolean }
          if (!refuse) stored = enabled
          await new Promise<void>((resolve) => { answer = resolve })
          return refuse ? status(500, { error: { code: 'internal_error', message: 'x' } }) : contactGroup('fleet', 'Flotte', { enabled })
        },
      },
    ])
    const { queryClient } = renderWithProviders(<ContactGroupsPage />, { route: '/administration/business/contact-groups' })
    await screen.findByRole('table', { name: i18n.t('contactGroups.title') })
    const fleet = () => within(row('Flotte'))
    const isOn = (on: boolean) => {
      expect((fleet().getByRole('switch') as HTMLInputElement).checked).toBe(on)
      expect(fleet().getByText(i18n.t(`contactGroups.status.${on ? 'on' : 'off'}`))).toBeInTheDocument()
    }
    isOn(false)
    await user.click(fleet().getByRole('switch'))
    isOn(true)
    // The server has stored it, the answer is on its way: the list says «on» already.
    await act(async () => {
      await queryClient.refetchQueries()
      await new Promise((resolve) => setTimeout(resolve, 0)) // the page hears of it a task later
    })
    isOn(true)
    await act(async () => answer())
    await waitFor(() => expect(fleet().getByRole('switch')).not.toHaveAttribute('aria-busy'))
    isOn(true)

    refuse = true
    await user.click(fleet().getByRole('switch'))
    isOn(false)
    await act(async () => answer())
    expect(await screen.findByText(i18n.t('contactGroups.saveError'))).toBeInTheDocument()
    isOn(true)
  })

  it('says a refusal in the UI language', async () => {
    const user = userEvent.setup()
    install([
      {
        method: 'PUT',
        match: /\/contact-groups\/fleet$/,
        handler: () =>
          status(422, { error: { code: 'unprocessable_entity', message: 'English', details: { reason: 'contact_group_inactive' } } }),
      },
    ])
    renderWithProviders(<ContactGroupsPage />, { route: '/administration/business/contact-groups' })
    await screen.findByRole('table', { name: i18n.t('contactGroups.title') })
    await user.click(within(row('Flotte')).getByRole('switch'))
    expect(await screen.findByText(i18n.t('apiRefusal.reasons.contact_group_inactive'))).toBeInTheDocument()
  })

  it('a role without the write reads the list and switches nothing', async () => {
    install([
      {
        method: 'GET',
        match: /\/auth\/me$/,
        handler: () => ({
          user: { id: 'user-1', dealershipId: 'dealership-1', firstName: 'Test', lastName: 'Sales', email: 's@example.ch', accessRoles: ['sales'], isDealerManager: false, status: 'active', version: 1 },
          activeDealership: { id: 'dealership-1', legalName: 'Test Motors AG', dealerGroupId: 'group-1' },
          memberships: [{ id: 'dealership-1', legalName: 'Test Motors AG', dealerGroupId: 'group-1' }],
          entitlements: ['sales'],
          writableCapabilities: [],
        }),
      },
    ])
    renderWithProviders(<ContactGroupsPage />, { route: '/administration/business/contact-groups' })
    await screen.findByRole('table', { name: i18n.t('contactGroups.title') })
    expect(screen.getByText(i18n.t('contactGroups.readOnly'))).toBeInTheDocument()
    for (const name of ['Privat', 'Flotte']) expect(within(row(name)).getByRole('switch')).toBeDisabled()
  })
})
