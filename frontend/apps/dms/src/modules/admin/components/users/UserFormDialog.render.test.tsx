// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, status } from '../../../../test/fakeBackend'
import type { LocationRead, UserAdminRead } from '../../../../api/types'
import { location } from '../../../../test/fixtures'
import { UserFormDialog } from './UserFormDialog'

// KAN-200 — the one user form: an invitation sends every field the PRD
// names with an Idempotency-Key; an edit PATCHes only what changed with
// If-Match, and shows the
// last-manager refusal in the UI language (from its reason code).

const DEALERSHIP = 'dealership-1'
const LOCATIONS: LocationRead[] = [
  location({ id: 'loc-1', name: 'Zürich Nord' }),
  location({ id: 'loc-2', name: 'Zürich Süd', code: 'ZH-SUED' }),
]

function existing(overrides: Partial<UserAdminRead> = {}): UserAdminRead {
  return {
    id: 'u-1',
    dealershipId: DEALERSHIP,
    firstName: 'Anna',
    lastName: 'Keller',
    email: 'anna@example.ch',
    phone: '+41791234567',
    role: 'sales',
    accessRoles: ['sales'],
    isDealerManager: true,
    employmentStatus: 'active',
    authIdentityId: 'local:u-1',
    status: 'active',
    version: 3,
    createdAt: '2026-01-01T00:00:00Z',
    updatedAt: '2026-01-01T00:00:00Z',
    createdBy: null,
    updatedBy: null,
    directDial: null,
    employeeNumber: null,
    department: null,
    lineManagerUserId: null,
    salesAdvisorCode: null,
    commissionRelevant: false,
    validFrom: null,
    validTo: null,
    invitedAt: null,
    lastLoginAt: null,
    deactivatedAt: null,
    deactivationReason: null,
    hasSignatureImage: false,
    invitationExpiresAt: null,
    primaryLocationId: 'loc-1',
    additionalLocationIds: [],
    ...overrides,
  }
}

const COLLEAGUE = existing({ id: 'u-9', firstName: 'Boss', lastName: 'Meier', email: 'boss@example.ch' })

describe('UserFormDialog (KAN-200)', () => {
  it('invites a colleague with the organisation, access and validity fields', async () => {
    const user = userEvent.setup()
    let saved: UserAdminRead | null = null
    const backend = installFakeBackend([
      {
        method: 'POST',
        match: /\/dealerships\/dealership-1\/users$/,
        handler: (req) => status(201, existing({ id: 'u-new', ...(req.body as object), version: 1 })),
      },
    ])
    renderWithProviders(
      <UserFormDialog
        opened
        onClose={() => {}}
        dealershipId={DEALERSHIP}
        user={null}
        locations={LOCATIONS}
        colleagues={[COLLEAGUE]}
        selfId="u-9"
        onSaved={(u) => {
          saved = u
        }}
      />,
    )
    const dialog = within(await screen.findByRole('dialog'))
    await user.type(dialog.getByLabelText(/^Vorname/), 'Dana')
    await user.type(dialog.getByLabelText(/^Nachname/), 'Vogel')
    await user.type(dialog.getByLabelText(/^E-Mail \(Anmeldung\)/), 'dana@example.ch')
    await user.type(dialog.getByLabelText(/^Mobile/), '+41791112233')
    await user.click(dialog.getByRole('checkbox', { name: (n) => n.startsWith('Aftersales') }))
    // KAN-914 (D-A-49): no user is given a category of the standard texts any more.
    expect(dialog.queryByLabelText('Dokumente')).not.toBeInTheDocument()
    await user.type(dialog.getByLabelText(/^Zugang bis/), '31.03.2027')
    await user.click(dialog.getByRole('button', { name: 'Einladung senden' }))

    await waitFor(() => expect(saved).not.toBeNull())
    // One click, one request: the kit dialog's submit is the form's own.
    expect(backend.callsTo(/\/dealerships\/dealership-1\/users$/, 'POST')).toHaveLength(1)
    const [post] = backend.callsTo(/\/dealerships\/dealership-1\/users$/, 'POST')
    expect(post.headers.get('Idempotency-Key')).toBeTruthy()
    expect(post.body).toMatchObject({
      firstName: 'Dana',
      lastName: 'Vogel',
      email: 'dana@example.ch',
      phone: '+41791112233',
      role: 'sales',
      accessRoles: ['sales', 'aftersales'],
      isDealerManager: false,
      validTo: '2027-03-31',
      validFrom: null,
      commissionRelevant: false,
    })
    expect(saved!.version).toBe(1)
  })

  it('edits only what changed, with If-Match, and says a last-manager refusal as the API does', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([
      {
        method: 'PATCH',
        match: /\/users\/u-1$/,
        handler: () =>
          status(400, { error: { code: 'bad_request', message: 'This dealership must always have at least one active manager — cannot remove or deactivate its last one.', details: { reason: 'last_manager' } } }),
      },
    ])
    renderWithProviders(
      <UserFormDialog opened onClose={() => {}} dealershipId={DEALERSHIP} user={existing()} locations={LOCATIONS} colleagues={[COLLEAGUE]} selfId="u-9" onSaved={() => {}} />,
    )
    const dialog = within(await screen.findByRole('dialog'))
    expect(dialog.getByLabelText(/^E-Mail \(Anmeldung\)/)).toBeDisabled() // an active user's address is recovery, not an edit
    await user.clear(dialog.getByLabelText(/^Abteilung/))
    await user.type(dialog.getByLabelText(/^Abteilung/), 'Verkauf')
    await user.click(dialog.getByRole('switch', { name: /Betriebs-Admin dieses Betriebs/ }))
    await user.click(dialog.getByRole('button', { name: 'Speichern' }))

    // FR-A-13's refusal in the UI language, from its reason code — never the API's English.
    expect(await screen.findByRole('alert')).toHaveTextContent('mindestens einen aktiven Betriebs-Admin')
    expect(screen.getByRole('alert')).not.toHaveTextContent('at least one active manager')
    expect(backend.callsTo(/\/users\/u-1$/, 'PATCH')).toHaveLength(1)
    const [patch] = backend.callsTo(/\/users\/u-1$/, 'PATCH')
    expect(patch.headers.get('If-Match')).toBe('3')
    expect(patch.body).toEqual({ department: 'Verkauf', isDealerManager: false })
  })

  // KAN-1830: only a stale version is «inzwischen geändert»; a taken address has its own words (validation test).
  it('a stale version still says the user was changed meanwhile', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      {
        method: 'PATCH',
        match: /\/users\/u-1$/,
        handler: () =>
          status(409, { error: { code: 'conflict', message: 'User has been modified.', details: { currentVersion: 4, ifMatchVersion: 3 } } }),
      },
    ])
    renderWithProviders(
      <UserFormDialog opened onClose={() => {}} dealershipId={DEALERSHIP} user={existing()} locations={LOCATIONS} colleagues={[COLLEAGUE]} selfId="u-9" onSaved={() => {}} />,
    )
    const dialog = within(await screen.findByRole('dialog'))
    await user.type(dialog.getByLabelText(/^Abteilung/), 'Verkauf')
    await user.click(dialog.getByRole('button', { name: 'Speichern' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(i18n.t('usersAdmin.form.conflict'))
    expect(screen.getByRole('alert')).not.toHaveTextContent(i18n.t('apiRefusal.reasons.user_email_taken'))
  })

  it('uploads a new signature image as the raw body with If-Match', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([
      { method: 'PUT', match: /\/users\/u-1\/signature$/, handler: () => existing({ version: 4, hasSignatureImage: true }) },
    ])
    let saved: UserAdminRead | null = null
    renderWithProviders(
      <UserFormDialog opened onClose={() => {}} dealershipId={DEALERSHIP} user={existing()} locations={LOCATIONS} colleagues={[COLLEAGUE]} selfId="u-9" onSaved={(u) => { saved = u }} />,
    )
    const dialog = within(await screen.findByRole('dialog'))
    const file = new File([new Uint8Array([0x89, 0x50, 0x4e, 0x47])], 'unterschrift.png', { type: 'image/png' })
    // Mantine's FileInput is a button over a hidden <input type="file">; the
    // signature's is the last one (the photo's comes first, KAN-401).
    const inputs = screen.getByRole('dialog').querySelectorAll('input[type="file"]')
    const input = inputs[inputs.length - 1] as HTMLInputElement
    await user.upload(input, file)
    await user.click(dialog.getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(saved).not.toBeNull())
    const puts = backend.callsTo(/\/users\/u-1\/signature$/, 'PUT')
    expect(puts).toHaveLength(1)
    expect(puts[0].headers.get('If-Match')).toBe('3')
    expect(puts[0].headers.get('Content-Type')).toBe('image/png')
    expect(puts[0].body).toBe(file) // the image itself, never base64 or multipart
    expect(backend.callsTo(/\/users\/u-1$/, 'PATCH')).toHaveLength(0) // nothing else changed
    expect(saved!.hasSignatureImage).toBe(true)
  })

  it('uploads a photo as the raw body with If-Match (KAN-401)', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([
      { method: 'PUT', match: /\/users\/u-1\/photo$/, handler: () => existing({ version: 4, hasPhoto: true }) },
    ])
    let saved: UserAdminRead | null = null
    renderWithProviders(
      <UserFormDialog opened onClose={() => {}} dealershipId={DEALERSHIP} user={existing()} locations={LOCATIONS} colleagues={[COLLEAGUE]} selfId="u-9" onSaved={(u) => { saved = u }} />,
    )
    const dialog = within(await screen.findByRole('dialog'))
    const file = new File([new Uint8Array([0xff, 0xd8, 0xff, 0xe0])], 'anna.jpg', { type: 'image/jpeg' })
    // The photo's file input comes first (identity section), the signature's after it.
    const [photoInput] = Array.from(screen.getByRole('dialog').querySelectorAll('input[type="file"]')) as HTMLInputElement[]
    await user.upload(photoInput, file)
    await user.click(dialog.getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(saved).not.toBeNull())
    const puts = backend.callsTo(/\/users\/u-1\/photo$/, 'PUT')
    expect(puts).toHaveLength(1)
    expect(puts[0].headers.get('If-Match')).toBe('3')
    expect(puts[0].headers.get('Content-Type')).toBe('image/jpeg')
    expect(puts[0].body).toBe(file)
    expect(backend.callsTo(/\/users\/u-1\/signature$/, 'PUT')).toHaveLength(0)
    expect(saved!.hasPhoto).toBe(true)
  })

  it("shows a user's connected accounts to the manager and revokes one (KAN-201)", async () => {
    const user = userEvent.setup()
    // The manager's read: provider, scopes and status only (D-A-15).
    const grant = { id: 'grant-1', provider: 'microsoft_365', scopes: ['Mail.Send'], status: 'active', version: 1 }
    let revoked = false
    const backend = installFakeBackend([
      {
        method: 'GET',
        match: /\/users\/u-1\/connected-accounts$/,
        handler: () => ({ items: [revoked ? { ...grant, status: 'revoked', version: 2 } : grant] }),
      },
      {
        method: 'DELETE',
        match: /\/users\/u-1\/connected-accounts\/grant-1$/,
        handler: () => {
          revoked = true
          return { ...grant, status: 'revoked', version: 2 }
        },
      },
    ])
    renderWithProviders(
      <UserFormDialog opened onClose={() => {}} dealershipId={DEALERSHIP} user={existing()} locations={LOCATIONS} colleagues={[COLLEAGUE]} selfId="u-9" onSaved={() => {}} />,
    )
    const dialog = within(await screen.findByRole('dialog'))
    expect(dialog.getByText('Verbundene Konten')).toBeInTheDocument()
    const row = (await dialog.findByText('Microsoft 365')).closest('tr') as HTMLElement
    expect(dialog.queryByText('Konto')).not.toBeInTheDocument() // no address column for the manager
    expect(dialog.queryByText('Zuletzt verwendet')).not.toBeInTheDocument()
    await user.click(within(row).getByRole('button', { name: 'Trennen' }))
    await user.click(within(row).getByRole('button', { name: 'Ja, trennen' }))

    await waitFor(() => expect(backend.callsTo(/\/connected-accounts\/grant-1$/, 'DELETE')).toHaveLength(1))
    const [call] = backend.callsTo(/\/connected-accounts\/grant-1$/, 'DELETE')
    expect(call.pathname).toBe('/dealerships/dealership-1/users/u-1/connected-accounts/grant-1')
    expect(call.headers.get('If-Match')).toBe('1')
    expect(await dialog.findByText('Getrennt')).toBeInTheDocument()
    // A revoke is not a save of the user being edited.
    expect(backend.callsTo(/\/users\/u-1$/, 'PATCH')).toHaveLength(0)
  })

  it('says beside each role what it may change, and where what it reads is set (KAN-1640)', async () => {
    const user = userEvent.setup()
    installFakeBackend([])
    renderWithProviders(
      <UserFormDialog opened onClose={() => {}} dealershipId={DEALERSHIP} user={null} locations={LOCATIONS} colleagues={[COLLEAGUE]} selfId="u-9" onSaved={() => {}} />,
    )
    const dialog = within(await screen.findByRole('dialog'))
    // The extra roles: each checkbox carries its role's sentence in its hint, beside the label.
    const aftersales = dialog.getByRole('checkbox', { name: (n) => n.startsWith('Aftersales') })
    expect(aftersales.closest('.mantine-Checkbox-root')?.textContent).toContain(i18n.t('usersAdmin.accessRoleSummary.aftersales'))
    expect(dialog.getByRole('checkbox', { name: (n) => n.startsWith(i18n.t('usersAdmin.accessRole.auditor')) }).closest('.mantine-Checkbox-root')?.textContent).toContain(i18n.t('usersAdmin.accessRoleSummary.auditor'))
    // The main role's list names what each may change.
    await user.click(dialog.getByRole('textbox', { name: (n) => n.startsWith(i18n.t('usersAdmin.fields.primaryRole')) }))
    const listbox = await screen.findByRole('listbox')
    expect(within(listbox).getByText(i18n.t('usersAdmin.accessRoleSummary.technician'))).toBeInTheDocument()
    expect(within(listbox).getByText(i18n.t('usersAdmin.accessRoleSummary.sales'))).toBeInTheDocument()
    // Reading is the Betrieb's setting, said once.
    expect(dialog.getByTestId('access-role-read-note').textContent).toBe(i18n.t('usersAdmin.accessRoleReadNote'))
    expect(dialog.getByTestId('access-role-read-note').textContent).toContain('Verwaltung › Betrieb › Leserechte')
  })
})
