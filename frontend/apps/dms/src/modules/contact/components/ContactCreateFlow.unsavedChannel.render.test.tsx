// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { ContactCreateFlow } from './ContactCreateFlow'
import frContactCreate from '../../../i18n/locales/fr/contactCreate.json'
import itContactCreate from '../../../i18n/locales/it/contactCreate.json'
import enContactCreate from '../../../i18n/locales/en/contactCreate.json'


/**
 * The flow's own «Weiter» / «Kontakt erstellen» by its label (KAN-1116): a role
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

/**
 * Step 2 as these tests start it (KAN-1116): the flow opened on an individual,
 * as an «Add» with a type does (`initialContactType`), so no test pays for
 * step 1 and its «Weiter». Step 1 → 2 itself is walked in
 * ContactCreateFlow.kan951.render.test.tsx.
 */
async function fillName(user: ReturnType<typeof userEvent.setup>, container: HTMLElement) {
  await screen.findByText(i18n.t('contactDetail.contactPoints.phoneNumbers'))
  await enter(user, container.querySelector<HTMLInputElement>('input[data-path="firstName"]')!, 'Anna')
  await enter(user, container.querySelector<HTMLInputElement>('input[data-path="lastName"]')!, 'Muster')
}

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('ContactCreateFlow — the channel rule (KAN-924)', () => {
  // The flow is walked once, in German; French, Italian and English are the
  // same two keys, checked on their strings (KAN-1116: one mount per language
  // re-rendered the whole form and loaded each language whole).
  it('says the rule at the channels before any submit, and marks it there after one (de; fr, it, en on the strings)', async () => {
    const user = userEvent.setup()
    const backend = installCreateBackend()
    const { container } = renderWithProviders(<ContactCreateFlow initialContactType="individual" onSuccess={() => {}} onCancel={() => {}} />)
    await fillName(user, container)

    const rule = () => screen.getByTestId('contact-point-rule')
    expect(rule()).toHaveTextContent(RULE.de)
    expect(rule()).not.toHaveAttribute('role', 'alert')

    await user.click(flowButton(i18n.t('contactCreate.actions.submit')))
    expect(rule()).toHaveAttribute('role', 'alert')
    expect(rule()).toHaveTextContent(i18n.t('contactCreate.validation.contactPointRequired'))
    expect(backend.callsTo(/^\/contacts$/, 'POST')).toHaveLength(0)

    // Read from the shards, not by loading each language whole into i18n.
    const shards = [['fr', frContactCreate], ['it', itContactCreate], ['en', enContactCreate]] as const
    for (const [lng, shard] of shards) {
      expect(shard.contactPointRule).toBe(RULE[lng])
      expect(shard.validation.contactPointRequired).toBeTruthy()
      expect(shard.validation.contactPointRequired).not.toBe(i18n.t('contactCreate.validation.contactPointRequired'))
    }
  })

  it('counts and sends an e-mail typed into its row without the row\'s own «Speichern»', async () => {
    const user = userEvent.setup()
    const created = vi.fn()
    const backend = installCreateBackend()
    const { container } = renderWithProviders(<ContactCreateFlow initialContactType="individual" onSuccess={created} onCancel={() => {}} />)
    await fillName(user, container)

    await user.click(screen.getByRole('button', { name: new RegExp(i18n.t('contactDetail.contactPoints.addEmail'), 'i') }))
    await enter(user, container.querySelector<HTMLInputElement>('input[type="email"]')!, 'anna@example.ch')
    // No «Speichern» on the row: straight to «Kontakt erstellen».
    await user.click(flowButton(i18n.t('contactCreate.actions.submit')))

    await waitFor(() => expect(created).toHaveBeenCalledTimes(1))
    expect(screen.queryByText(i18n.t('contactCreate.validation.contactPointRequired'))).not.toBeInTheDocument()
    const [post] = backend.callsTo(/^\/contacts$/, 'POST')
    expect((post.body as { emails: unknown[] }).emails).toEqual([
      { emailType: 'personal', emailAddress: 'anna@example.ch', isPrimary: true, label: null },
    ])
  })
})
