// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, status } from '../../../../test/fakeBackend'
import { location } from '../../../../test/fixtures'
import { UserFormDialog } from './UserFormDialog'

// KAN-1180 (E2E 2026-12-15, KAN-956 F4; ui-forms.md): «Einladung senden»
// checks the required fields and the e-mail's shape before it sends and says
// so at each field — the button stays enabled, nothing is posted until they
// pass. A server 422 naming one of these fields lands at that field.

const USERS_POST = /\/dealerships\/dealership-1\/users$/

function renderInvite() {
  renderWithProviders(
    <UserFormDialog
      opened
      onClose={() => {}}
      dealershipId="dealership-1"
      user={null}
      locations={[location({ id: 'loc-1', name: 'Zürich Nord' })]}
      colleagues={[]}
      selfId="u-9"
      onSaved={() => {}}
    />,
  )
}

const field = (dialog: ReturnType<typeof within>, label: RegExp) => dialog.getByLabelText(label) as HTMLInputElement
const errorOf = (input: HTMLInputElement) => {
  const id = input.getAttribute('aria-describedby')?.split(' ').find((part) => part.endsWith('-error'))
  return id ? document.getElementById(id)?.textContent ?? null : null
}

describe('UserFormDialog — the invitation is checked before it is sent (KAN-1180)', () => {
  it('an empty submit says what is missing at each required field and posts nothing', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([{ method: 'POST', match: USERS_POST, handler: () => status(201, {}) }])
    renderInvite()
    const dialog = within(await screen.findByRole('dialog'))

    const send = dialog.getByRole('button', { name: i18n.t('usersAdmin.form.invite') })
    expect(send).toBeEnabled()
    await user.click(send)

    expect(errorOf(field(dialog, /^Vorname/))).toBe(i18n.t('usersAdmin.form.missing.firstName'))
    expect(errorOf(field(dialog, /^Nachname/))).toBe(i18n.t('usersAdmin.form.missing.lastName'))
    expect(errorOf(field(dialog, /^E-Mail \(Anmeldung\)/))).toBe(i18n.t('usersAdmin.form.missing.email'))
    expect(field(dialog, /^Vorname/)).toHaveAttribute('aria-invalid', 'true')
    // the dialog is long: the first refused field takes the focus, so it is in view
    await waitFor(() => expect(field(dialog, /^Vorname/)).toHaveFocus())
    expect(backend.callsTo(USERS_POST, 'POST')).toHaveLength(0)
  })

  it('«not-an-email» is refused at the e-mail field with the format sentence, nothing posted', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([{ method: 'POST', match: USERS_POST, handler: () => status(201, {}) }])
    renderInvite()
    const dialog = within(await screen.findByRole('dialog'))
    await user.type(field(dialog, /^Vorname/), 'Dana')
    await user.type(field(dialog, /^Nachname/), 'Vogel')
    await user.type(field(dialog, /^E-Mail \(Anmeldung\)/), 'not-an-email')

    await user.click(dialog.getByRole('button', { name: i18n.t('usersAdmin.form.invite') }))

    expect(errorOf(field(dialog, /^E-Mail \(Anmeldung\)/))).toBe(i18n.t('apiRefusal.fields.emailAddress'))
    expect(errorOf(field(dialog, /^Vorname/))).toBeNull()
    await waitFor(() => expect(field(dialog, /^E-Mail \(Anmeldung\)/)).toHaveFocus())
    expect(backend.callsTo(USERS_POST, 'POST')).toHaveLength(0)
  })

  it('a corrected field loses its sentence as it is typed, and the invitation then goes out once', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([{ method: 'POST', match: USERS_POST, handler: () => status(201, { id: 'u-new', version: 1 }) }])
    renderInvite()
    const dialog = within(await screen.findByRole('dialog'))
    await user.click(dialog.getByRole('button', { name: i18n.t('usersAdmin.form.invite') }))

    await user.type(field(dialog, /^Vorname/), 'Dana')
    expect(errorOf(field(dialog, /^Vorname/))).toBeNull()
    await user.type(field(dialog, /^Nachname/), 'Vogel')
    await user.type(field(dialog, /^E-Mail \(Anmeldung\)/), 'dana@example.ch')
    await user.click(dialog.getByRole('button', { name: i18n.t('usersAdmin.form.invite') }))

    await waitFor(() => expect(backend.callsTo(USERS_POST, 'POST')).toHaveLength(1))
  })

  it('a server 422 naming the e-mail lands at the e-mail field, not only above the form', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      {
        method: 'POST',
        match: USERS_POST,
        handler: () =>
          status(422, {
            error: {
              code: 'unprocessable_entity',
              message: 'Request validation failed.',
              details: { errors: [{ type: 'value_error', loc: ['body', 'email'], msg: 'value is not a valid email address' }] },
            },
          }),
      },
    ])
    renderInvite()
    const dialog = within(await screen.findByRole('dialog'))
    await user.type(field(dialog, /^Vorname/), 'Dana')
    await user.type(field(dialog, /^Nachname/), 'Vogel')
    // passes the form's shape check, refused by the API's stricter EmailStr
    await user.type(field(dialog, /^E-Mail \(Anmeldung\)/), 'dana@example.invalid')
    await user.click(dialog.getByRole('button', { name: i18n.t('usersAdmin.form.invite') }))

    await waitFor(() => expect(errorOf(field(dialog, /^E-Mail \(Anmeldung\)/))).toBe(i18n.t('apiRefusal.fields.emailAddress')))
    expect(screen.queryByText(/value is not a valid email address/)).not.toBeInTheDocument()
    // changing the value takes the server's sentence away
    await user.type(field(dialog, /^E-Mail \(Anmeldung\)/), 'x')
    expect(errorOf(field(dialog, /^E-Mail \(Anmeldung\)/))).toBeNull()
  })

  // KAN-1830: a taken address was «Dieser Benutzer wurde inzwischen geändert» above the form, which was untrue.
  it('a taken e-mail address is said at «E-Mail» as taken, naming no Betrieb, and not as a change by somebody else', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      {
        method: 'POST',
        match: USERS_POST,
        handler: () =>
          status(409, {
            error: {
              code: 'conflict',
              message: 'A user with this email address already exists.',
              details: { reason: 'user_email_taken', field: 'email', email: 'dana@example.ch' },
            },
          }),
      },
    ])
    renderInvite()
    const dialog = within(await screen.findByRole('dialog'))
    await user.type(field(dialog, /^Vorname/), 'Dana')
    await user.type(field(dialog, /^Nachname/), 'Vogel')
    await user.type(field(dialog, /^E-Mail \(Anmeldung\)/), 'dana@example.ch')
    await user.click(dialog.getByRole('button', { name: i18n.t('usersAdmin.form.invite') }))

    const said = i18n.t('apiRefusal.reasons.user_email_taken')
    await waitFor(() => expect(errorOf(field(dialog, /^E-Mail \(Anmeldung\)/))).toBe(said))
    expect(said).toContain('bereits einen Benutzer mit dieser E-Mail-Adresse')
    expect(said).not.toMatch(/Betrieb/)
    expect(screen.queryByText(i18n.t('usersAdmin.form.conflict'))).not.toBeInTheDocument()
    expect(screen.queryByText(/already exists/)).not.toBeInTheDocument()
    await waitFor(() => expect(field(dialog, /^E-Mail \(Anmeldung\)/)).toHaveFocus())
  })

  it('a 422 naming two fields says each at its own field, a too-long name as such', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      {
        method: 'POST',
        match: USERS_POST,
        handler: () =>
          status(422, {
            error: {
              code: 'unprocessable_entity',
              message: 'Request validation failed.',
              details: {
                errors: [
                  { type: 'string_too_long', loc: ['body', 'firstName'], msg: 'String should have at most 100 characters' },
                  { type: 'value_error', loc: ['body', 'email'], msg: 'value is not a valid email address' },
                ],
              },
            },
          }),
      },
    ])
    renderInvite()
    const dialog = within(await screen.findByRole('dialog'))
    await user.type(field(dialog, /^Vorname/), 'Dana')
    await user.type(field(dialog, /^Nachname/), 'Vogel')
    await user.type(field(dialog, /^E-Mail \(Anmeldung\)/), 'dana@example.invalid')
    await user.click(dialog.getByRole('button', { name: i18n.t('usersAdmin.form.invite') }))

    await waitFor(() => expect(errorOf(field(dialog, /^Vorname/))).toBe(i18n.t('usersAdmin.form.tooLong', { count: 100 })))
    expect(errorOf(field(dialog, /^E-Mail \(Anmeldung\)/))).toBe(i18n.t('apiRefusal.fields.emailAddress'))
    expect(errorOf(field(dialog, /^Nachname/))).toBeNull()
  })

  it('a name takes no more than the API\'s 100 characters', async () => {
    installFakeBackend([])
    renderInvite()
    const dialog = within(await screen.findByRole('dialog'))
    expect(field(dialog, /^Vorname/)).toHaveAttribute('maxlength', '100')
    expect(field(dialog, /^Nachname/)).toHaveAttribute('maxlength', '100')
  })
})
