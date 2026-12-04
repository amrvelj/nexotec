// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { ContactCreateFlow } from './ContactCreateFlow'

// KAN-924 — «Kontakt erstellen» ignored an e-mail typed into its channel row
// until that row's own «Speichern» was clicked, then said «Fügen Sie
// mindestens eine Telefonnummer oder E-Mail-Adresse hinzu»; and the rule was
// nowhere on the form before the submit. Now a typed-but-unsaved row counts
// (and is sent), and the rule stands at the channel groups from the start,
// marked there when a submit lacks both.

const RULE = {
  de: 'Mindestens eine Telefonnummer oder E-Mail-Adresse ist nötig.',
  fr: 'Au moins un numéro de téléphone ou une adresse e-mail est requis.',
  it: 'È necessario almeno un numero di telefono o un indirizzo e-mail.',
  en: 'At least one phone number or email address is required.',
} as const

function installCreateBackend() {
  return installFakeBackend([
    { match: /^\/contacts\/duplicate-check$/, handler: () => ({ items: [], nextCursor: null }) },
    { method: 'POST', match: /^\/contacts$/, handler: (req) => ({ id: 'new-1', ...(req.body as object) }) },
  ])
}

async function fillName(user: ReturnType<typeof userEvent.setup>, container: HTMLElement) {
  await user.click(screen.getByRole('button', { name: i18n.t('contactCreate.actions.next') }))
  await screen.findByText(i18n.t('contactDetail.contactPoints.phoneNumbers'))
  await user.type(container.querySelector<HTMLInputElement>('input[data-path="firstName"]')!, 'Anna')
  await user.type(container.querySelector<HTMLInputElement>('input[data-path="lastName"]')!, 'Muster')
}

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('ContactCreateFlow — the channel rule (KAN-924)', () => {
  for (const lng of ['de', 'fr', 'it', 'en'] as const) {
    it(`says the rule at the channels before any submit, and marks it there after one (${lng})`, async () => {
      await i18n.changeLanguage(lng)
      const user = userEvent.setup()
      const backend = installCreateBackend()
      const { container } = renderWithProviders(<ContactCreateFlow onSuccess={() => {}} onCancel={() => {}} />)
      await fillName(user, container)

      const rule = screen.getByTestId('contact-point-rule')
      expect(rule).toHaveTextContent(RULE[lng])
      expect(rule).not.toHaveAttribute('role', 'alert')

      await user.click(screen.getByRole('button', { name: i18n.t('contactCreate.actions.submit') }))
      expect(screen.getByTestId('contact-point-rule')).toHaveAttribute('role', 'alert')
      expect(screen.getByTestId('contact-point-rule')).toHaveTextContent(i18n.t('contactCreate.validation.contactPointRequired'))
      expect(backend.callsTo(/^\/contacts$/, 'POST')).toHaveLength(0)
    })
  }

  it('counts and sends an e-mail typed into its row without the row\'s own «Speichern»', async () => {
    const user = userEvent.setup()
    const created = vi.fn()
    const backend = installCreateBackend()
    const { container } = renderWithProviders(<ContactCreateFlow onSuccess={created} onCancel={() => {}} />)
    await fillName(user, container)

    await user.click(screen.getByRole('button', { name: new RegExp(i18n.t('contactDetail.contactPoints.addEmail'), 'i') }))
    await user.type(container.querySelector<HTMLInputElement>('input[type="email"]')!, 'anna@example.ch')
    // No «Speichern» on the row: straight to «Kontakt erstellen».
    await user.click(screen.getByRole('button', { name: i18n.t('contactCreate.actions.submit') }))

    await waitFor(() => expect(created).toHaveBeenCalledTimes(1))
    expect(screen.queryByText(i18n.t('contactCreate.validation.contactPointRequired'))).not.toBeInTheDocument()
    const [post] = backend.callsTo(/^\/contacts$/, 'POST')
    expect((post.body as { emails: unknown[] }).emails).toEqual([
      { emailType: 'personal', emailAddress: 'anna@example.ch', isPrimary: true, label: null },
    ])
  })
})
