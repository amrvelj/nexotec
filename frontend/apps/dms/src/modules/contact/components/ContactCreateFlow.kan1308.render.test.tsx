// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status } from '../../../test/fakeBackend'
import { ContactCreateFlow } from './ContactCreateFlow'

// KAN-1308 (Anto, 22.12.2026): the new contact on one page — the type is a choice at its top, what
// is always needed stands in front, every other field of the record is folded under «Weitere
// Angaben», and what is sent is what the two-step form sent.

function installCreateBackend(post: (body: unknown) => unknown = (body) => ({ id: 'new-1', ...(body as object) })) {
  return installFakeBackend([
    { match: /^\/contacts\/duplicate-check$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [{ id: 'user-1', label: 'Test Advisor' }] }) },
    { match: /^\/dealerships\/dealership-1\/contact-groups$/, handler: () => ({ items: [] }) },
    { method: 'POST', match: /^\/contacts$/, handler: (req) => post(req.body) },
  ])
}

async function enter(user: ReturnType<typeof userEvent.setup>, field: HTMLElement, text: string) {
  await user.click(field)
  await user.paste(text)
}

const path = (container: HTMLElement, name: string) => container.querySelector<HTMLInputElement>(`input[data-path="${name}"]`)!
const more = () => screen.getByRole('button', { name: i18n.t('contactCreate.moreDetails') })
const submit = () => screen.getByText(i18n.t('contactCreate.actions.submit')).closest('button') as HTMLButtonElement

async function addEmail(user: ReturnType<typeof userEvent.setup>, value: string) {
  const emails = screen.getAllByText(i18n.t('contactDetail.contactPoints.emailAddresses'))[0].parentElement as HTMLElement
  await user.click(within(emails).getByRole('button', { name: new RegExp(i18n.t('contactDetail.contactPoints.addEmail'), 'i') }))
  await enter(user, within(emails).getByRole('textbox', { name: i18n.t('contactDetail.contactPoints.emailValueColumn') }), value)
}

/** Where `b` stands after `a` in the document. */
const before = (a: Element, b: Element) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING)

describe('«Neuer Kontakt» is one page (KAN-1308)', () => {
  it('has no step line and no «Weiter»: the type is a choice at the top, the submit is there at once', async () => {
    installCreateBackend()
    renderWithProviders(<ContactCreateFlow onSuccess={() => {}} onCancel={() => {}} />)
    const type = await screen.findByRole('radiogroup', { name: i18n.t('contactCreate.steps.type') })
    expect(within(type).getByRole('radio', { name: i18n.t('contactCreate.type.individual.label') })).toBeChecked()
    expect(within(type).getByRole('radio', { name: i18n.t('contactCreate.type.business.label') })).not.toBeChecked()
    expect(screen.queryByText(i18n.t('contactCreate.actions.next'))).not.toBeInTheDocument()
    expect(screen.queryByText(i18n.t('contactCreate.actions.back'))).not.toBeInTheDocument()
    expect(screen.queryByText(i18n.t('contactCreate.steps.details'))).not.toBeInTheDocument()
    expect(submit()).toBeInTheDocument()
  })

  it('a person: salutation, names, phone, e-mail, language and roles in front, in this order; the rest folded', async () => {
    installCreateBackend()
    const { container } = renderWithProviders(<ContactCreateFlow onSuccess={() => {}} onCancel={() => {}} />)
    await screen.findByText(i18n.t('contactDetail.contactPoints.phoneNumbers'))
    const front = [
      path(container, 'salutation'),
      path(container, 'firstName'),
      path(container, 'lastName'),
      screen.getAllByText(i18n.t('contactDetail.contactPoints.phoneNumbers'))[0],
      screen.getAllByText(i18n.t('contactDetail.contactPoints.emailAddresses'))[0],
      path(container, 'language'),
      screen.getByRole('textbox', { name: (n) => n.startsWith(i18n.t('contactCreate.fields.roles')) }),
      more(),
    ]
    front.forEach((element, index) => {
      expect(element).toBeVisible()
      if (index > 0) expect(before(front[index - 1], element)).toBe(true)
    })

    // Folded when the form opens: mounted, not on screen.
    expect(more()).toHaveAttribute('aria-expanded', 'false')
    for (const name of ['title', 'birthDate', 'nationality', 'gender', 'preferredChannel', 'source', 'iban', 'website', 'notes']) {
      const field = container.querySelector(`[data-path="${name}"]`)
      expect(field, name).not.toBeNull()
      expect(field, name).not.toBeVisible()
      expect(before(more(), field!), name).toBe(true)
    }

    await userEvent.setup().click(more())
    expect(more()).toHaveAttribute('aria-expanded', 'true')
    // Inside, the two-step form's order.
    const inside = ['title', 'birthDate', 'nationality', 'gender', 'preferredChannel', 'lifecycleStatus', 'source', 'marketingConsent', 'paymentTerms', 'creditLimit', 'iban', 'vatRegistered', 'vatStatusConfirmed', 'contactSince', 'nextFollowUp', 'website', 'newsletter', 'tags', 'notes', 'hasAddress']
      .map((name) => container.querySelector(`[data-path="${name}"]`))
      .filter((field): field is Element => field !== null)
    expect(inside.length).toBeGreaterThanOrEqual(18)
    inside.forEach((field, index) => {
      expect(field).toBeVisible()
      if (index > 0) expect(before(inside[index - 1], field)).toBe(true)
    })
  })

  it('a company: name, legal form and UID in front, no salutation; changing the type keeps what was typed', async () => {
    const user = userEvent.setup()
    installCreateBackend()
    const { container } = renderWithProviders(<ContactCreateFlow onSuccess={() => {}} onCancel={() => {}} />)
    await screen.findByText(i18n.t('contactDetail.contactPoints.phoneNumbers'))
    await enter(user, path(container, 'firstName'), 'Anna')
    await addEmail(user, 'anna@example.ch')

    await user.click(screen.getByRole('radio', { name: i18n.t('contactCreate.type.business.label') }))
    expect(path(container, 'salutation')).toBeNull()
    expect(path(container, 'firstName')).toBeNull()
    const company = [path(container, 'companyName'), path(container, 'legalForm'), path(container, 'taxId')]
    company.forEach((field) => expect(field).toBeVisible())
    expect(before(company[0], company[1]) && before(company[1], company[2])).toBe(true)
    expect(before(company[2], screen.getAllByText(i18n.t('contactDetail.contactPoints.phoneNumbers'))[0])).toBe(true)
    // The e-mail typed before the change is still in its row.
    expect(screen.getByDisplayValue('anna@example.ch')).toBeInTheDocument()

    await user.click(screen.getByRole('radio', { name: i18n.t('contactCreate.type.individual.label') }))
    expect(path(container, 'firstName')).toHaveValue('Anna')
  })
})

describe('«Neuer Kontakt» sends what the two-step form sent (KAN-1308)', () => {
  it('a person, with nothing under «Weitere Angaben» touched', async () => {
    const user = userEvent.setup()
    const created = vi.fn()
    const backend = installCreateBackend()
    const { container } = renderWithProviders(<ContactCreateFlow onSuccess={created} onCancel={() => {}} />)
    await screen.findByText(i18n.t('contactDetail.contactPoints.phoneNumbers'))
    await enter(user, path(container, 'firstName'), 'Anna')
    await enter(user, path(container, 'lastName'), 'Muster')
    await addEmail(user, 'anna@example.ch')
    await user.click(submit())

    await waitFor(() => expect(created).toHaveBeenCalledTimes(1))
    const [post] = backend.callsTo(/^\/contacts$/, 'POST')
    expect(post.body).toEqual({
      contactType: 'individual',
      language: 'de',
      salutation: null,
      preferredChannel: null,
      phones: [],
      emails: [{ emailType: 'personal', emailAddress: 'anna@example.ch', isPrimary: true, label: null }],
      addresses: [],
      roles: ['customer'],
      lifecycleStatus: 'prospect',
      source: null,
      marketingConsent: false,
      website: null,
      newsletter: false,
      paymentTerms: null,
      creditLimit: null,
      iban: null,
      vatRegistered: false,
      vatStatusConfirmed: false,
      contactSince: null,
      nextFollowUp: null,
      tags: [],
      contactGroups: [],
      notes: null,
      firstName: 'Anna',
      lastName: 'Muster',
      title: null,
      gender: 'unspecified',
      birthDate: null,
      nationality: null,
    })
  })

  it('a company never sends a salutation, even one chosen before the type was changed', async () => {
    const user = userEvent.setup()
    const created = vi.fn()
    const backend = installCreateBackend()
    const { container } = renderWithProviders(<ContactCreateFlow onSuccess={created} onCancel={() => {}} />)
    await screen.findByText(i18n.t('contactDetail.contactPoints.phoneNumbers'))
    await user.click(path(container, 'salutation'))
    await user.click(await screen.findByRole('option', { name: i18n.t('contactEnums.salutation.herr') }))
    await user.click(screen.getByRole('radio', { name: i18n.t('contactCreate.type.business.label') }))
    await enter(user, path(container, 'companyName'), 'Muster AG')
    await addEmail(user, 'info@muster.ch')
    await user.click(submit())

    await waitFor(() => expect(created).toHaveBeenCalledTimes(1))
    const body = backend.callsTo(/^\/contacts$/, 'POST')[0].body as Record<string, unknown>
    expect(body.contactType).toBe('business')
    expect(body.salutation).toBeNull()
    expect(body.companyName).toBe('Muster AG')
    expect(body).not.toHaveProperty('firstName')
  })
})

describe('«Weitere Angaben» opens when a refused save names a field inside it (KAN-1308)', () => {
  const refuse = (loc: (string | number)[]) =>
    status(422, {
      error: { code: 'unprocessable_entity', message: 'Request validation failed.', details: { errors: [{ type: 'value_error', loc, msg: 'refused' }] } },
    })

  async function submitRefused(loc: (string | number)[], said: string) {
    const user = userEvent.setup()
    installCreateBackend(() => refuse(loc))
    const { container } = renderWithProviders(<ContactCreateFlow onSuccess={() => {}} onCancel={() => {}} />)
    await screen.findByText(i18n.t('contactDetail.contactPoints.phoneNumbers'))
    await enter(user, path(container, 'firstName'), 'Anna')
    await enter(user, path(container, 'lastName'), 'Muster')
    await addEmail(user, 'anna@example.ch')
    expect(more()).toHaveAttribute('aria-expanded', 'false')
    await user.click(submit())
    await screen.findByText(said)
    return container
  }

  // The `loc` values are the API's own (ContactCreate): a field's validator names the field, an
  // address row's names the row, a rule over the whole body (the same e-mail twice) names the body.
  it('opens for the IBAN, and says which field', async () => {
    const container = await submitRefused(['body', 'iban'], i18n.t('apiRefusal.fields.iban'))
    await waitFor(() => expect(more()).toHaveAttribute('aria-expanded', 'true'))
    expect(path(container, 'iban')).toBeVisible()
  })

  it('opens for a refused address row (its postal code)', async () => {
    await submitRefused(['body', 'addresses', 0], i18n.t('apiRefusal.invalid'))
    await waitFor(() => expect(more()).toHaveAttribute('aria-expanded', 'true'))
  })

  it('stays folded for a field in front', async () => {
    await submitRefused(['body', 'emails', 0, 'emailAddress'], i18n.t('apiRefusal.fields.emailAddress'))
    expect(more()).toHaveAttribute('aria-expanded', 'false')
  })

  it('stays folded for a front row\'s own field (its label)', async () => {
    await submitRefused(['body', 'phones', 0, 'label'], i18n.t('apiRefusal.invalid'))
    expect(more()).toHaveAttribute('aria-expanded', 'false')
  })

  it('stays folded when the same e-mail stands twice (the body is refused, no field named)', async () => {
    await submitRefused(['body'], i18n.t('apiRefusal.invalid'))
    expect(more()).toHaveAttribute('aria-expanded', 'false')
  })
})
