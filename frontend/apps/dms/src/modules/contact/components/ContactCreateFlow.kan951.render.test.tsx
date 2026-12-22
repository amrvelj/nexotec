// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status } from '../../../test/fakeBackend'
import { contact } from '../../../test/fixtures'
import { ContactCreateFlow } from './ContactCreateFlow'
import frApiRefusal from '../../../i18n/locales/fr/apiRefusal.json'
import itApiRefusal from '../../../i18n/locales/it/apiRefusal.json'
import enApiRefusal from '../../../i18n/locales/en/apiRefusal.json'
import { ContactCreateDialog } from './ContactCreateDialog'
import { COMPACT_PHONE_INPUT_MIN_WIDTH } from '../../../components/PhoneInput'
import { OverviewTab } from './contact-detail/OverviewTab'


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

// KAN-951 (E2E on staging, 2026-12-03) — in the new-contact dialog «keine-email»
// with its row's «Speichern» was taken as a saved row with no word, and «12»
// in a phone row was refused (by the create's 422) with no word on why; the
// create form held fewer fields than the record on Contact 360; step 2 opened
// with the focus on «Kontakt erstellen».

const DE = {
  email: 'E-Mail-Adresse: Geben Sie eine vollständige Adresse mit @ und Domain ein, z. B. name@beispiel.ch.',
  phone: 'Telefonnummer: Geben Sie die ganze Nummer mit Vorwahl ein, z. B. 079 123 45 67 – mit Landesvorwahl 7 bis 15 Ziffern.',
}

function installCreateBackend(post: (body: unknown) => unknown = (body) => ({ id: 'new-1', ...(body as object) })) {
  return installFakeBackend([
    { match: /^\/contacts\/duplicate-check$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [{ id: 'user-1', label: 'Test Advisor' }, { id: 'user-2', label: 'Rita Rossi' }] }) },
    {
      match: /^\/dealerships\/dealership-1\/contact-groups$/,
      handler: () => ({ items: [{ valueCode: 'fleet', labelDe: 'Flotte', labelFr: 'Flotte', labelIt: 'Flotta', labelEn: 'Fleet', sortOrder: 0, active: true, enabled: true }] }),
    },
    { method: 'POST', match: /^\/contacts$/, handler: (req) => post(req.body) },
  ])
}

/** The form is one page (KAN-1308): it is there once its channel groups are. */
async function atDetails() {
  await screen.findByText(i18n.t('contactDetail.contactPoints.phoneNumbers'))
}

/** Every field but the few always needed is folded under «Weitere Angaben» (KAN-1308). */
async function openMoreDetails(user: ReturnType<typeof userEvent.setup>) {
  const more = screen.getByRole('button', { name: i18n.t('contactCreate.moreDetails') })
  expect(more).toHaveAttribute('aria-expanded', 'false')
  await user.click(more)
  expect(more).toHaveAttribute('aria-expanded', 'true')
}

async function fillName(user: ReturnType<typeof userEvent.setup>, container: HTMLElement) {
  await atDetails()
  await enter(user, container.querySelector<HTMLInputElement>('input[data-path="firstName"]')!, 'Anna')
  await enter(user, container.querySelector<HTMLInputElement>('input[data-path="lastName"]')!, 'Muster')
}

/** The channel group headed `heading` (its row group sits beside the heading). */
function channelGroup(heading: string): HTMLElement {
  return screen.getAllByText(heading)[0].parentElement as HTMLElement
}

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('ContactCreateFlow — a channel row refuses a value without its format (KAN-951)', () => {
  it('refuses «keine-email» in its row, says what is expected, and keeps it out of the rows (de; fr, it, en on the strings)', async () => {
    const user = userEvent.setup()
    installCreateBackend()
    renderWithProviders(<ContactCreateFlow initialContactType="individual" onSuccess={() => {}} onCancel={() => {}} />)
    await atDetails()

    const emails = channelGroup(i18n.t('contactDetail.contactPoints.emailAddresses'))
    await user.click(within(emails).getByRole('button', { name: new RegExp(i18n.t('contactDetail.contactPoints.addEmail'), 'i') }))
    await enter(user, within(emails).getByRole('textbox', { name: i18n.t('contactDetail.contactPoints.emailValueColumn') }), 'keine-email')
    await user.click(within(emails).getByRole('button', { name: i18n.t('contactDetail.contactPoints.save') }))

    const alert = await within(emails).findByRole('alert')
    expect(alert).toHaveTextContent(DE.email)
    // Still the add row: nothing was taken over as a saved row.
    expect(within(emails).getByRole('button', { name: i18n.t('contactDetail.contactPoints.save') })).toBeInTheDocument()
    expect(within(emails).queryByRole('button', { name: new RegExp(i18n.t('contactDetail.contactPoints.addEmail'), 'i') })).not.toBeInTheDocument()

    // The same refusal in the other languages is the same key, checked on its
    // strings (KAN-1116: one mount per language re-rendered the whole form and
    // loaded each language whole): said in each, and not in German.
    for (const shard of [frApiRefusal, itApiRefusal, enApiRefusal]) {
      expect(shard.fields.emailAddress).toBeTruthy()
      expect(shard.fields.emailAddress).not.toBe(DE.email)
    }
  })

  it('refuses «12» in a phone row and says what is expected', async () => {
    const user = userEvent.setup()
    installCreateBackend()
    renderWithProviders(<ContactCreateFlow initialContactType="individual" onSuccess={() => {}} onCancel={() => {}} />)
    await atDetails()

    const phones = channelGroup(i18n.t('contactDetail.contactPoints.phoneNumbers'))
    await user.click(within(phones).getByRole('button', { name: new RegExp(i18n.t('contactDetail.contactPoints.addPhone'), 'i') }))
    await enter(user, within(phones).getByRole('textbox', { name: i18n.t('contactDetail.phoneInput.number') }), '12')
    await user.click(within(phones).getByRole('button', { name: i18n.t('contactDetail.contactPoints.save') }))

    expect(await within(phones).findByRole('alert')).toHaveTextContent(DE.phone)
  })

  it('refuses an unsaved invalid e-mail at «Kontakt erstellen», sending nothing', async () => {
    const user = userEvent.setup()
    const backend = installCreateBackend()
    const { container } = renderWithProviders(<ContactCreateFlow initialContactType="individual" onSuccess={() => {}} onCancel={() => {}} />)
    await fillName(user, container)
    const emails = channelGroup(i18n.t('contactDetail.contactPoints.emailAddresses'))
    await user.click(within(emails).getByRole('button', { name: new RegExp(i18n.t('contactDetail.contactPoints.addEmail'), 'i') }))
    await enter(user, within(emails).getByRole('textbox', { name: i18n.t('contactDetail.contactPoints.emailValueColumn') }), 'keine-email')
    await user.click(flowButton(i18n.t('contactCreate.actions.submit')))

    expect(await screen.findByText(DE.email)).toBeInTheDocument()
    expect(backend.callsTo(/^\/contacts$/, 'POST')).toHaveLength(0)
  })

  it('names the field when the API refuses a value the form let through', async () => {
    const user = userEvent.setup()
    installCreateBackend(() =>
      status(422, {
        error: {
          code: 'unprocessable_entity',
          message: 'Request validation failed.',
          details: { errors: [{ type: 'value_error', loc: ['body', 'emails', 0, 'emailAddress'], msg: 'value is not a valid email address' }] },
        },
      }),
    )
    const { container } = renderWithProviders(<ContactCreateFlow initialContactType="individual" onSuccess={() => {}} onCancel={() => {}} />)
    await fillName(user, container)
    const emails = channelGroup(i18n.t('contactDetail.contactPoints.emailAddresses'))
    await user.click(within(emails).getByRole('button', { name: new RegExp(i18n.t('contactDetail.contactPoints.addEmail'), 'i') }))
    await enter(user, within(emails).getByRole('textbox', { name: i18n.t('contactDetail.contactPoints.emailValueColumn') }), 'anna@example.invalid')
    await user.click(flowButton(i18n.t('contactCreate.actions.submit')))

    expect(await screen.findByText(DE.email)).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('apiRefusal.invalid'))).not.toBeInTheDocument()
  })
})

describe('ContactCreateFlow — the create form is the edit form (KAN-951)', () => {
  // The record's fields that are not entered: numbered, stamped or derived by
  // the server, or the address card's read line (the create form enters the
  // address field by field below «Adresse hinzufügen»).
  const NOT_ENTERED = new Set(['address', 'canton', 'cantonDerived', 'contactNumber', 'created', 'lastChanged'])

  const ownText = (label: string) => (_: string, el: Element | null) =>
    !!el && Array.from(el.childNodes).some((n) => n.nodeType === 3 && n.textContent?.trim() === label)

  it('shows every field Contact 360 shows for the record (an individual contact)', async () => {
    installCreateBackend()
    const fields = i18n.t('contactDetail.overview.fields', { returnObjects: true }) as Record<string, string>

    // What the record's edit form shows …
    const save = vi.fn().mockResolvedValue(undefined)
    const overview = renderWithProviders(
      <OverviewTab
        contact={contact({ roles: ['customer'] })}
        phones={[]}
        emails={[]}
        onSaveField={save}
        isConflict={() => false}
        onReload={vi.fn()}
        onSaveAddress={save}
        onCreatePhone={save}
        onUpdatePhone={save}
        onDeletePhone={save}
        onCreateEmail={save}
        onUpdateEmail={save}
        onDeleteEmail={save}
        countryOptions={[]}
        locale="de-CH"
      />,
    )
    await screen.findAllByText(fields.firstName)
    const shown = Object.entries(fields).filter(([key, label]) => !NOT_ENTERED.has(key) && screen.queryAllByText(ownText(label)).length > 0)
    overview.unmount()
    // (the guard has teeth: the record shows the fields the ticket found missing)
    expect(shown.map(([key]) => key)).toEqual(expect.arrayContaining(['title', 'gender', 'website', 'contactGroups', 'advisor', 'paymentTerms']))

    // … the create form shows too.
    renderWithProviders(<ContactCreateFlow initialContactType="individual" onSuccess={() => {}} onCancel={() => {}} />)
    await atDetails()
    const missing = shown.filter(([, label]) => screen.queryAllByText(ownText(label)).length === 0).map(([key]) => key)
    expect(missing).toEqual([])
  })

  it('sends the record\'s fields with the create', async () => {
    const user = userEvent.setup()
    const created = vi.fn()
    const backend = installCreateBackend()
    const { container } = renderWithProviders(<ContactCreateFlow initialContactType="individual" onSuccess={created} onCancel={() => {}} />)
    await fillName(user, container)
    await openMoreDetails(user)
    await enter(user, screen.getByLabelText(i18n.t('contactDetail.overview.fields.title')), 'Dr.')
    await enter(user, screen.getByLabelText(i18n.t('contactDetail.overview.fields.website')), 'muster.ch')
    await enter(user, screen.getByLabelText(i18n.t('contactDetail.overview.fields.iban')), 'CH93 0076 2011 6238 5295 7')
    await user.click(screen.getByLabelText(i18n.t('contactDetail.overview.fields.newsletter')))
    const emails = channelGroup(i18n.t('contactDetail.contactPoints.emailAddresses'))
    await user.click(within(emails).getByRole('button', { name: new RegExp(i18n.t('contactDetail.contactPoints.addEmail'), 'i') }))
    await enter(user, within(emails).getByRole('textbox', { name: i18n.t('contactDetail.contactPoints.emailValueColumn') }), 'anna@example.ch')
    await user.click(flowButton(i18n.t('contactCreate.actions.submit')))

    await waitFor(() => expect(created).toHaveBeenCalledTimes(1))
    const [post] = backend.callsTo(/^\/contacts$/, 'POST')
    expect(post.body).toMatchObject({
      title: 'Dr.',
      gender: 'unspecified',
      website: 'muster.ch',
      iban: 'CH93 0076 2011 6238 5295 7',
      newsletter: true,
      contactGroups: [],
      tags: [],
    })
    // D-24: the advisor is left to the API (the acting user) until the user picks another.
    expect(post.body).not.toHaveProperty('advisorId')
  })
})

describe('ContactCreateFlow — the form opens on its first field (KAN-951)', () => {
  it('puts the focus on the first field, not on «Kontakt erstellen»', async () => {
    installCreateBackend()
    // In its dialog, as every door opens it: the dialog places the focus (KAN-946).
    renderWithProviders(<ContactCreateDialog opened onClose={() => {}} onCreated={() => {}} />)
    await atDetails()

    const submit = flowButton(i18n.t('contactCreate.actions.submit'))
    await waitFor(() => expect(document.activeElement).not.toBe(submit))
    // KAN-1206, ADR-380 (13): a person's first field is the salutation.
    const salutation = screen.getByRole('textbox', { name: i18n.t('contactCreate.fields.salutation') })
    expect(document.activeElement).toBe(salutation)
  })
})

describe('ContactCreateFlow — the salutation is the first field (KAN-1206, ADR-380 (13))', () => {
  it('a person: the salutation comes before the names, and the correspondence language after the e-mail addresses', async () => {
    const user = userEvent.setup()
    installCreateBackend()
    renderWithProviders(<ContactCreateFlow onSuccess={() => {}} onCancel={() => {}} />)
    await atDetails()

    const salutation = screen.getByRole('textbox', { name: i18n.t('contactCreate.fields.salutation') })
    expect(screen.getAllByRole('textbox')[0]).toBe(salutation)
    // With an e-mail row open, the order of the fields on the page (KAN-1308).
    const emails = channelGroup(i18n.t('contactDetail.contactPoints.emailAddresses'))
    await user.click(within(emails).getByRole('button', { name: new RegExp(i18n.t('contactDetail.contactPoints.addEmail'), 'i') }))
    const email = within(emails).getByRole('textbox', { name: i18n.t('contactDetail.contactPoints.emailValueColumn') })
    const all = screen.getAllByRole('textbox')
    const language = screen.getByRole('textbox', { name: (n) => n.startsWith(i18n.t('contactCreate.fields.correspondenceLanguage')) })
    const firstName = screen.getByRole('textbox', { name: (n) => n.startsWith(i18n.t('contactCreate.fields.firstName')) })
    expect(all[0]).toBe(salutation)
    expect(all.indexOf(salutation)).toBeLessThan(all.indexOf(firstName))
    expect(all.indexOf(salutation)).toBeLessThan(all.indexOf(language))
    expect(all.indexOf(email)).toBeGreaterThan(all.indexOf(firstName))
    expect(all.indexOf(language)).toBeGreaterThan(all.indexOf(email))
  })

  it('a company has no salutation: its first field is the company name', async () => {
    installCreateBackend()
    renderWithProviders(<ContactCreateFlow initialContactType="business" onSuccess={() => {}} onCancel={() => {}} />)
    await screen.findByText(i18n.t('contactDetail.contactPoints.phoneNumbers'))

    expect(screen.queryByRole('textbox', { name: i18n.t('contactCreate.fields.salutation') })).toBeNull()
    const companyName = screen.getByRole('textbox', { name: (n) => n.startsWith(i18n.t('contactCreate.fields.companyName')) })
    expect(screen.getAllByRole('textbox')[0]).toBe(companyName)
    const language = screen.getByRole('textbox', { name: (n) => n.startsWith(i18n.t('contactCreate.fields.correspondenceLanguage')) })
    expect(screen.getAllByRole('textbox').indexOf(language)).toBeGreaterThan(0)
  })
})

describe('ContactCreateDialog — a saved channel row stays on one line (KAN-951)', () => {
  // Mantine's modal widths (px) and its body padding on either side.
  const MODAL_WIDTH = { lg: 620, xl: 780 } as const
  const BODY_PADDING = 16

  it('is wide enough for the rows\' column template, so consent and the row menu keep their line', async () => {
    const user = userEvent.setup()
    installCreateBackend()
    renderWithProviders(<ContactCreateDialog opened onClose={() => {}} onCreated={() => {}} />)
    await atDetails()
    const emails = channelGroup(i18n.t('contactDetail.contactPoints.emailAddresses'))
    await user.click(within(emails).getByRole('button', { name: new RegExp(i18n.t('contactDetail.contactPoints.addEmail'), 'i') }))
    await enter(user, within(emails).getByRole('textbox', { name: i18n.t('contactDetail.contactPoints.emailValueColumn') }), 'anna@example.ch')
    await user.click(within(emails).getByRole('button', { name: i18n.t('contactDetail.contactPoints.save') }))

    // The saved row's template (KAN-460): its fixed columns, the value column's
    // minimum and five 4px gaps — the narrowest group that keeps one line.
    const row = (await within(emails).findByRole('checkbox', { name: i18n.t('contactDetail.contactPoints.consent') })).closest('[data-row-layout]') as HTMLElement
    const template = row.dataset.columnTemplate!
    expect(template).toContain(`min(${COMPACT_PHONE_INPUT_MIN_WIDTH}px`)
    const fixed = template.replace(/minmax\(.*?1fr\)/, '').match(/\d+px/g)!.map((px) => Number.parseInt(px, 10))
    const needed = fixed.reduce((a, b) => a + b, 0) + COMPACT_PHONE_INPUT_MIN_WIDTH + 5 * 4

    const sized = Array.from(document.querySelectorAll<HTMLElement>('[style*="--modal-size"]'))
    const size = sized[0]?.style.getPropertyValue('--modal-size')
    expect(size).toBe('var(--modal-size-xl)')
    expect(MODAL_WIDTH.xl - 2 * BODY_PADDING).toBeGreaterThanOrEqual(needed)
    // (at «lg» the rows stacked: the defect)
    expect(MODAL_WIDTH.lg - 2 * BODY_PADDING).toBeLessThan(needed)
  })
})

describe('Contacts — one term for the next follow-up (KAN-951)', () => {
  it('names the list column as Contact 360 names the field, in every language', async () => {
    for (const lng of ['de', 'fr', 'it', 'en'] as const) {
      await i18n.loadLanguages(lng)
      const fixed = i18n.getFixedT(lng)
      expect(fixed('contactsList.columns.nextFollowUp')).toBe(fixed('contactDetail.overview.fields.nextFollowUp'))
    }
    expect(i18n.getFixedT('de')('contactsList.columns.nextFollowUp')).toBe('Nächste Kontaktaufnahme')
  })
})
