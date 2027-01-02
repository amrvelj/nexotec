// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, status } from '../../../../test/fakeBackend'
import { contact, email } from '../../../../test/fixtures'
import { ContactDetailPage } from '../../pages/ContactDetailPage'

// KAN-951 (E2E on staging, 2026-12-03) — on Contact 360 an IBAN «CH00 1234»
// was refused (422) with «Einige Angaben sind ungültig. Bitte prüfen Sie sie
// und versuchen Sie es erneut.», which does not say what is wrong; a channel
// row's refusal sat in the row's 18px star column. The schema 422 names the
// field (`details.errors[].loc`); the screen now says the field and its format.

const refused = (loc: (string | number)[]) =>
  status(422, {
    error: {
      code: 'unprocessable_entity',
      message: 'Request validation failed.',
      details: { errors: [{ type: 'value_error', loc, msg: 'Value error' }] },
    },
  })

function render() {
  installFakeBackend([
    { match: /^\/contacts\/c1$/, method: 'GET', handler: () => contact({ id: 'c1', iban: null }) },
    { match: /^\/contacts\/c1$/, method: 'PATCH', handler: () => refused(['body', 'iban']) },
    { match: /^\/contacts\/c1\/phones$/, method: 'GET', handler: () => ({ items: [] }) },
    { match: /^\/contacts\/c1\/phones$/, method: 'POST', handler: () => refused(['body', 'phoneE164']) },
    { match: /^\/contacts\/c1\/emails$/, method: 'GET', handler: () => ({ items: [email({ id: 'e-1', type: 'personal', value: 'hans@example.ch', isPrimary: true })] }) },
    { match: /^\/contacts\/c1\/vehicles$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/contacts\/c1\/external-ids$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/contacts\/c1\/audit-log$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [] }) },
    { match: /^\/dealerships\/dealership-1\/contact-groups$/, handler: () => ({ items: [] }) },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/contacts/:id" element={<ContactDetailPage />} />
    </Routes>,
    { route: '/contacts/c1' },
  )
}

const rowOf = (label: string) => screen.getByText(label).parentElement as HTMLElement

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('Contact 360 — a refused value says its field and format (KAN-951)', () => {
  for (const lng of ['de', 'fr', 'it', 'en'] as const) {
    it(`names the IBAN and its format, never the general sentence (${lng})`, async () => {
      await i18n.changeLanguage(lng)
      const user = userEvent.setup()
      render()
      await screen.findAllByText(i18n.t('contactDetail.overview.fields.iban'))
      const row = rowOf(i18n.t('contactDetail.overview.fields.iban'))
      await user.click(within(row).getByText(i18n.t('common.notSet')))
      await user.type(within(row).getByRole('textbox'), 'CH00 1234{Enter}')

      const alert = await within(row).findByRole('alert')
      expect(alert).toHaveTextContent(i18n.t('apiRefusal.fields.iban'))
      expect(alert).toHaveTextContent('IBAN')
      expect(alert).toHaveTextContent('CH93 0076 2011 6238 5295 7')
      expect(alert).not.toHaveTextContent(i18n.t('apiRefusal.invalid'))
    })
  }

  it('says a refused phone number in a line of its own under the add row', async () => {
    const user = userEvent.setup()
    render()
    const heading = (await screen.findAllByText(i18n.t('contactDetail.contactPoints.phoneNumbers'))).at(-1)!
    const phones = heading.parentElement as HTMLElement
    await user.click(within(phones).getByRole('button', { name: new RegExp(i18n.t('contactDetail.contactPoints.addPhone'), 'i') }))
    await user.type(within(phones).getByRole('textbox', { name: i18n.t('contactDetail.phoneInput.number') }), '12')
    await user.click(within(phones).getByRole('button', { name: i18n.t('contactDetail.contactPoints.save') }))

    const alert = await within(phones).findByRole('alert')
    expect(alert).toHaveTextContent(
      'Telefonnummer: Geben Sie die ganze Nummer mit Vorwahl ein, z. B. 079 123 45 67 – mit Landesvorwahl 7 bis 15 Ziffern.',
    )
    // The whole row's width, not the star column it used to land in.
    // KAN-1919: the kit's RefusalLine, placed by its row part.
    expect(alert.closest<HTMLElement>('[data-row-part="add-error"]')?.style.gridColumn).toBe('1 / -1')
  })
})
