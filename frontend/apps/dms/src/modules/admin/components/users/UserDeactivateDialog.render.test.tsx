// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, status } from '../../../../test/fakeBackend'
import type { UserAdminRead } from '../../../../api/types'
import { UserDeactivateDialog } from './UserDeactivateDialog'

// KAN-200 — the reassignment step (FR-A-37): every open group needs a
// decision before the leaver can be deactivated; the request carries the
// reason, one transfer per group (a colleague or null), If-Match and an
// Idempotency-Key.

function person(id: string, firstName: string, lastName: string, overrides: Partial<UserAdminRead> = {}): UserAdminRead {
  return {
    id,
    dealershipId: 'dealership-1',
    firstName,
    lastName,
    email: `${firstName.toLowerCase()}@example.ch`,
    phone: null,
    role: 'sales',
    accessRoles: ['sales'],
    isDealerManager: false,
    employmentStatus: 'active',
    authIdentityId: `local:${id}`,
    status: 'active',
    version: 4,
    createdAt: '2026-01-01T00:00:00Z',
    updatedAt: '2026-01-01T00:00:00Z',
    createdBy: null,
    updatedBy: null,
    ...overrides,
  }
}

const LEAVER = person('u-1', 'Lea', 'Ver')
const HEIR = person('u-2', 'Hans', 'Erbe')

describe('UserDeactivateDialog (KAN-200)', () => {
  it('lists what the leaver owns, needs a decision per group, and sends the hand-over', async () => {
    const user = userEvent.setup()
    let result: unknown = null
    const backend = installFakeBackend([
      {
        method: 'GET',
        match: /\/users\/u-1\/ownership$/,
        handler: () => ({
          groups: [
            { module: 'contact', group: 'contacts', count: 12 },
            { module: 'sales', group: 'offers', count: 3 },
          ],
          modules: ['aftersales', 'contact', 'inventory', 'parts', 'sales'],
        }),
      },
      {
        method: 'POST',
        match: /\/users\/u-1\/deactivate$/,
        handler: () => ({
          user: { ...LEAVER, status: 'deactivated', version: 5 },
          transfers: [
            { module: 'contact', group: 'contacts', toUserId: 'u-2', count: 12 },
            { module: 'sales', group: 'offers', toUserId: null, count: 3 },
          ],
        }),
      },
    ])
    renderWithProviders(
      <UserDeactivateDialog
        opened
        onClose={() => {}}
        dealershipId="dealership-1"
        user={LEAVER}
        colleagues={[LEAVER, HEIR]}
        onDone={(r) => {
          result = r
        }}
      />,
    )
    const dialog = within(await screen.findByRole('dialog'))
    expect(await dialog.findByText('Betreute Kontakte')).toBeInTheDocument()
    expect(dialog.getByText('Offene Offerten')).toBeInTheDocument()
    expect(dialog.getByText('12')).toBeInTheDocument()
    const confirm = dialog.getByRole('button', { name: 'Deaktivieren' })
    // KAN-847: never held back — an empty submit says what is missing and sends nothing.
    expect(confirm).toBeEnabled()
    await user.click(confirm)
    expect(await dialog.findByText('Geben Sie einen Grund ein.')).toBeInTheDocument()
    expect(dialog.getAllByText('Wählen Sie einen Kollegen oder «Nicht zuweisen».')).toHaveLength(2)
    expect(backend.callsTo(/\/deactivate$/, 'POST')).toHaveLength(0)

    await user.type(dialog.getByLabelText(/^Grund/), 'ausgetreten per 30.9.')
    expect(dialog.queryByText('Geben Sie einen Grund ein.')).toBeNull()
    await user.click(confirm) // the groups are still undecided
    expect(dialog.getAllByText('Wählen Sie einen Kollegen oder «Nicht zuweisen».')).toHaveLength(2)
    expect(backend.callsTo(/\/deactivate$/, 'POST')).toHaveLength(0)

    await user.click(dialog.getByRole('textbox', { name: 'Übergeben: Betreute Kontakte' }))
    await user.click(await screen.findByRole('option', { name: 'Hans Erbe' }))
    await user.click(dialog.getByRole('textbox', { name: 'Übergeben: Offene Offerten' }))
    await user.click(await screen.findByRole('option', { name: 'Nicht zuweisen (Warteschlange des Moduls)' }))
    expect(confirm).toBeEnabled()
    await user.click(confirm)

    await waitFor(() => expect(result).not.toBeNull())
    const [post] = backend.callsTo(/\/users\/u-1\/deactivate$/, 'POST')
    expect(post.headers.get('If-Match')).toBe('4')
    expect(post.headers.get('Idempotency-Key')).toBeTruthy()
    expect(post.body).toEqual({
      reason: 'ausgetreten per 30.9.',
      employmentStatus: 'terminated',
      transfers: [
        { module: 'contact', group: 'contacts', toUserId: 'u-2' },
        { module: 'sales', group: 'offers', toUserId: null },
      ],
    })
  })

  it('hands open records over without deactivating — the retry after a module failed', async () => {
    const user = userEvent.setup()
    let result: unknown = null
    const backend = installFakeBackend([
      {
        method: 'GET',
        match: /\/users\/u-1\/ownership$/,
        handler: () => ({ groups: [{ module: 'sales', group: 'offers', count: 3 }], modules: ['contact', 'sales'] }),
      },
      {
        method: 'POST',
        match: /\/users\/u-1\/ownership\/transfers$/,
        handler: () => ({ transfers: [{ module: 'sales', group: 'offers', toUserId: 'u-2', count: 3 }] }),
      },
    ])
    renderWithProviders(
      <UserDeactivateDialog
        opened
        onClose={() => {}}
        dealershipId="dealership-1"
        user={{ ...LEAVER, status: 'deactivated' }}
        colleagues={[LEAVER, HEIR]}
        mode="transfer"
        onDone={(r) => {
          result = r
        }}
      />,
    )
    const dialog = within(await screen.findByRole('dialog'))
    expect(dialog.getByText('Offene Vorgänge von Lea Ver übergeben')).toBeInTheDocument()
    expect(dialog.queryByLabelText(/Anstellung ist beendet/)).not.toBeInTheDocument()
    const confirm = dialog.getByRole('button', { name: 'Übergeben' })
    await user.click(await dialog.findByRole('textbox', { name: 'Übergeben: Offene Offerten' }))
    await user.click(await screen.findByRole('option', { name: 'Hans Erbe' }))
    expect(dialog.queryByText('Geben Sie einen Grund ein.')).toBeNull() // no reason needed for a plain hand-over
    await user.click(confirm)

    await waitFor(() => expect(result).not.toBeNull())
    const [post] = backend.callsTo(/\/users\/u-1\/ownership\/transfers$/, 'POST')
    expect(post.headers.get('If-Match')).toBeNull()
    expect(post.headers.get('Idempotency-Key')).toBeTruthy()
    expect(post.body).toEqual({ transfers: [{ module: 'sales', group: 'offers', toUserId: 'u-2' }], reason: null })
    expect(backend.callsTo(/\/deactivate$/, 'POST')).toHaveLength(0)
  })

  it('offers only active colleagues as receivers (FR-A-37)', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      {
        method: 'GET',
        match: /\/users\/u-1\/ownership$/,
        handler: () => ({ groups: [{ module: 'sales', group: 'offers', count: 1 }], modules: ['sales'] }),
      },
    ])
    const invited = person('u-3', 'Ida', 'Invited', { status: 'invited' })
    const suspended = person('u-4', 'Sven', 'Suspended', { status: 'suspended' })
    renderWithProviders(
      <UserDeactivateDialog opened onClose={() => {}} dealershipId="dealership-1" user={LEAVER} colleagues={[LEAVER, HEIR, invited, suspended]} onDone={() => {}} />,
    )
    const dialog = within(await screen.findByRole('dialog'))
    await user.click(await dialog.findByRole('textbox', { name: 'Übergeben: Offene Offerten' }))
    const options = (await screen.findAllByRole('option')).map((o) => o.textContent)
    expect(options).toEqual(['Nicht zuweisen (Warteschlange des Moduls)', 'Hans Erbe'])
  })

  it('lists the problems a 422 names, so the manager knows which group to change', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      {
        method: 'GET',
        match: /\/users\/u-1\/ownership$/,
        handler: () => ({ groups: [{ module: 'sales', group: 'offers', count: 2 }], modules: ['sales'] }),
      },
      {
        method: 'POST',
        match: /\/users\/u-1\/deactivate$/,
        handler: () =>
          status(422, {
            error: {
              code: 'unprocessable_entity',
              message: 'The reassignment step is incomplete.',
              details: {
                problems: [
                  { module: 'sales', group: 'offers', reason: 'colleague_cannot_act_there', count: 1, message: 'sales/offers: 1 of these records belong to another business the colleague cannot act in — …' },
                  { module: 'contact', group: 'contacts', reason: 'undecided', message: 'contact/contacts: needs a decision: a colleague, or null to leave it unassigned' },
                ],
                openGroups: [],
              },
            },
          }),
      },
    ])
    renderWithProviders(<UserDeactivateDialog opened onClose={() => {}} dealershipId="dealership-1" user={LEAVER} colleagues={[LEAVER, HEIR]} onDone={() => {}} />)
    const dialog = within(await screen.findByRole('dialog'))
    await user.type(dialog.getByLabelText(/^Grund/), 'weg')
    await user.click(await dialog.findByRole('textbox', { name: 'Übergeben: Offene Offerten' }))
    await user.click(await screen.findByRole('option', { name: 'Hans Erbe' }))
    await user.click(dialog.getByRole('button', { name: 'Deaktivieren' }))
    // Each problem in the UI language, from its reason code — never the API's English.
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Die Übergabe ist noch nicht vollständig:')
    expect(alert).toHaveTextContent('Offene Offerten: 1 davon gehören zu einem anderen Betrieb')
    expect(alert).toHaveTextContent('Betreute Kontakte: braucht eine Entscheidung')
    expect(alert).not.toHaveTextContent('belong to another business')
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })

  it('says a last-manager refusal and keeps the dialog open', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      { method: 'GET', match: /\/users\/u-1\/ownership$/, handler: () => ({ groups: [], modules: ['contact', 'sales'] }) },
      {
        method: 'POST',
        match: /\/users\/u-1\/deactivate$/,
        handler: () => status(400, { error: { code: 'bad_request', message: 'This user is the last active manager of another dealership they are a member of — cannot deactivate them until that dealership has another manager.', details: { reason: 'last_manager_elsewhere' } } }),
      },
    ])
    renderWithProviders(<UserDeactivateDialog opened onClose={() => {}} dealershipId="dealership-1" user={LEAVER} colleagues={[LEAVER]} onDone={() => {}} />)
    const dialog = within(await screen.findByRole('dialog'))
    expect(await dialog.findByText('In keinem der 2 Module ist etwas offen.')).toBeInTheDocument()
    await user.type(dialog.getByLabelText(/^Grund/), 'weg')
    await user.click(dialog.getByRole('button', { name: 'Deaktivieren' }))
    // The sister-Betrieb case reads differently from the home one — and names no Betrieb.
    expect(await screen.findByRole('alert')).toHaveTextContent('letzte aktive Betriebs-Admin eines anderen Betriebs')
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })

  // KAN-437: a refusal the bundles have no reason for is said generically in
  // the UI language — a user who no longer exists, in French — and an unknown
  // hand-over problem names its group, never the API's English text.
  it('says a refusal without a known reason in French, never in the API\'s English text', async () => {
    await i18n.changeLanguage('fr')
    try {
      const user = userEvent.setup()
      let posts = 0
      installFakeBackend([
        { method: 'GET', match: /\/users\/u-1\/ownership$/, handler: () => ({ groups: [], modules: ['contact', 'sales'] }) },
        {
          method: 'POST',
          match: /\/users\/u-1\/deactivate$/,
          handler: () => {
            posts += 1
            if (posts === 1) return status(404, { error: { code: 'not_found', message: "User 'u-1' was not found.", details: null } })
            return status(422, {
              error: {
                code: 'unprocessable_entity',
                message: 'The reassignment step is incomplete.',
                details: { problems: [{ module: 'sales', group: 'offers', reason: 'module_failed', message: 'The module could not complete the hand-over.' }] },
              },
            })
          },
        },
      ])
      renderWithProviders(<UserDeactivateDialog opened onClose={() => {}} dealershipId="dealership-1" user={LEAVER} colleagues={[LEAVER]} onDone={() => {}} />)
      const dialog = within(await screen.findByRole('dialog'))
      await dialog.findByText(i18n.t('usersAdmin.deactivate.nothingOpen', { modules: 2 }))
      await user.type(dialog.getByRole('textbox', { name: (n) => n.startsWith(i18n.t('usersAdmin.deactivate.reason')) }), 'départ')
      await user.click(dialog.getByRole('button', { name: i18n.t('usersAdmin.deactivate.confirm') }))
      expect(await screen.findByRole('alert')).toHaveTextContent(i18n.t('apiRefusal.notFound'))
      expect(screen.getByRole('alert')).not.toHaveTextContent('was not found')

      await user.click(dialog.getByRole('button', { name: i18n.t('usersAdmin.deactivate.confirm') }))
      const what = i18n.t('usersAdmin.ownedGroup.sales.offers')
      expect(await screen.findByText(i18n.t('usersAdmin.deactivate.problems.other', { what }))).toBeInTheDocument()
      expect(screen.queryByText(/could not complete/)).not.toBeInTheDocument()
    } finally {
      await i18n.changeLanguage('de')
    }
  })
})
