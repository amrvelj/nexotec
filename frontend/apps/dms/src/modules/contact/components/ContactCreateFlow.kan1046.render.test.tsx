// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { ContactCreateFlow } from './ContactCreateFlow'


/**
 * The flow's own «Kontakt erstellen» by its label (KAN-1116): a role
 * query walks the whole form's accessibility tree, about 90 ms a time here.
 */
function flowButton(label: string): HTMLButtonElement {
  const buttons = screen
    .getAllByText(label)
    .map((text) => text.closest('button'))
    .filter((button): button is HTMLButtonElement => button !== null)
  expect(buttons).toHaveLength(1)
  return buttons[0]
}
/**
 * Puts `text` into `field` as one paste (KAN-1116): what these tests pin is the
 * value, its format check and the submit, never the keystrokes, and typing key
 * by key re-rendered the whole create form once per character.
 */
async function enter(user: ReturnType<typeof userEvent.setup>, field: HTMLElement, text: string) {
  await user.click(field)
  await user.paste(text)
}

// KAN-1046 (review of KAN-951): a saved e-mail row edited in place was judged only at
// «Kontakt erstellen», in the form; the advisor could not be cleared (D-24: nullable,
// clearable); the contact-groups label was a Text beside the field, not its label.

const EMAIL_FORMAT = 'E-Mail-Adresse: Geben Sie eine vollständige Adresse mit @ und Domain ein, z. B. name@beispiel.ch.'

function installCreateBackend() {
  return installFakeBackend([
    { match: /^\/contacts\/duplicate-check$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [{ id: 'user-1', label: 'Test Advisor' }, { id: 'user-2', label: 'Rita Rossi' }] }) },
    {
      match: /^\/dealerships\/dealership-1\/contact-groups$/,
      handler: () => ({ items: [{ valueCode: 'fleet', labelDe: 'Flotte', labelFr: 'Flotte', labelIt: 'Flotta', labelEn: 'Fleet', sortOrder: 0, active: true, enabled: true }] }),
    },
    { method: 'POST', match: /^\/contacts$/, handler: (req) => ({ id: 'new-1', ...(req.body as object) }) },
  ])
}

/** The one-page form (KAN-1308), opened on an individual, with its name filled in. */
async function toDetails(user: ReturnType<typeof userEvent.setup>, container: HTMLElement) {
  await screen.findByText(i18n.t('contactDetail.contactPoints.phoneNumbers'))
  await enter(user, container.querySelector<HTMLInputElement>('input[data-path="firstName"]')!, 'Anna')
  await enter(user, container.querySelector<HTMLInputElement>('input[data-path="lastName"]')!, 'Muster')
}

/** Every field but the few always needed is folded under «Weitere Angaben» (KAN-1308). */
async function openMoreDetails(user: ReturnType<typeof userEvent.setup>) {
  const more = screen.getByRole('button', { name: i18n.t('contactCreate.moreDetails') })
  expect(more).toHaveAttribute('aria-expanded', 'false')
  await user.click(more)
  expect(more).toHaveAttribute('aria-expanded', 'true')
}

function emailGroup(): HTMLElement {
  return screen.getAllByText(i18n.t('contactDetail.contactPoints.emailAddresses'))[0].parentElement as HTMLElement
}

async function saveEmail(user: ReturnType<typeof userEvent.setup>, value: string) {
  const emails = emailGroup()
  await user.click(within(emails).getByRole('button', { name: new RegExp(i18n.t('contactDetail.contactPoints.addEmail'), 'i') }))
  await enter(user, within(emails).getByRole('textbox', { name: i18n.t('contactDetail.contactPoints.emailValueColumn') }), value)
  await user.click(within(emails).getByRole('button', { name: i18n.t('contactDetail.contactPoints.save') }))
  await waitFor(() => expect(within(emails).queryByRole('button', { name: i18n.t('contactDetail.contactPoints.save') })).not.toBeInTheDocument())
}

describe('ContactCreateFlow — a saved row edited in place is refused in its row (KAN-1046)', () => {
  it('says the format in the row once the edited value leaves its field, and clears it once corrected', async () => {
    const user = userEvent.setup()
    installCreateBackend()
    const { container } = renderWithProviders(<ContactCreateFlow initialContactType="individual" onSuccess={() => {}} onCancel={() => {}} />)
    await toDetails(user, container)
    await saveEmail(user, 'anna@example.ch')

    const emails = emailGroup()
    const saved = within(emails).getByRole('textbox', { name: i18n.t('contactDetail.contactPoints.emailValueColumn') })
    await user.clear(saved)
    await enter(user, saved, 'keine-email')
    await user.tab()

    expect(await within(emails).findByRole('alert')).toHaveTextContent(EMAIL_FORMAT)

    await user.clear(saved)
    await enter(user, saved, 'anna@muster.ch')
    await user.tab()
    await waitFor(() => expect(within(emails).queryByRole('alert')).not.toBeInTheDocument())
  })
})

describe('ContactCreateFlow — the advisor can be cleared (KAN-1046, D-24)', () => {
  it('sends advisorId null once cleared, so the API creates the contact without an advisor', async () => {
    const user = userEvent.setup()
    const created = vi.fn()
    const backend = installCreateBackend()
    const { container } = renderWithProviders(<ContactCreateFlow initialContactType="individual" onSuccess={created} onCancel={() => {}} />)
    await toDetails(user, container)
    await saveEmail(user, 'anna@example.ch')
    await openMoreDetails(user)

    const advisor = screen.getByRole('textbox', { name: (n) => n.startsWith(i18n.t('contactDetail.overview.fields.advisor')) })
    expect(advisor).toHaveValue('Test Advisor')
    await user.click(screen.getByLabelText(i18n.t('common.clear')))
    expect(advisor).toHaveValue('')

    await user.click(flowButton(i18n.t('contactCreate.actions.submit')))
    await waitFor(() => expect(created).toHaveBeenCalledTimes(1))
    const [post] = backend.callsTo(/^\/contacts$/, 'POST')
    expect(post.body).toHaveProperty('advisorId', null)
  })
})

describe('ContactCreateFlow — the contact-groups label is its field\'s (KAN-1046)', () => {
  it('ties «Kontaktgruppen» to the MultiSelect as its label', async () => {
    const user = userEvent.setup()
    installCreateBackend()
    const { container } = renderWithProviders(<ContactCreateFlow initialContactType="individual" onSuccess={() => {}} onCancel={() => {}} />)
    await toDetails(user, container)
    await openMoreDetails(user)

    const label = i18n.t('contactDetail.overview.fields.contactGroups')
    const field = await screen.findByRole('textbox', { name: label })
    expect(field.getAttribute('aria-label')).toBeNull()
    expect(screen.getByText(label, { selector: 'label' })).toHaveAttribute('for', field.id)
  })
})
