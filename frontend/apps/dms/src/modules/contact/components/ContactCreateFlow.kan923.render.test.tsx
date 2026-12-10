// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { ContactCreateFlow } from './ContactCreateFlow'

// KAN-923 (Anto, 2026-12-08, option 1): «Neuer Kontakt» explained the phone
// and e-mail rows' «Bezeichnung» and consent before there was any row they
// could be about. The helper texts now appear only once a row exists.

function installCreateBackend() {
  return installFakeBackend([
    { match: /^\/contacts\/duplicate-check$/, handler: () => ({ items: [], nextCursor: null }) },
    { method: 'POST', match: /^\/contacts$/, handler: (req) => ({ id: 'new-1', ...(req.body as object) }) },
  ])
}

const labelHint = () => i18n.t('contactDetail.contactPoints.labelHint')
const consentHint = () => i18n.t('contactDetail.contactPoints.consentHint')

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('«Neuer Kontakt» — the channel helper texts wait for a row (KAN-923)', () => {
  for (const lng of ['de', 'fr', 'it', 'en'] as const) {
    it(`says neither helper text before a row exists, and both once one does (${lng})`, async () => {
      await i18n.changeLanguage(lng)
      const user = userEvent.setup()
      installCreateBackend()
      const { container } = renderWithProviders(<ContactCreateFlow onSuccess={() => {}} onCancel={() => {}} />)
      await user.click(screen.getByRole('button', { name: i18n.t('contactCreate.actions.next') }))
      await screen.findByText(i18n.t('contactDetail.contactPoints.phoneNumbers'))

      // Not on screen, not even for assistive technology, and no column
      // header carrying the hint icons.
      expect(screen.queryByText(labelHint())).not.toBeInTheDocument()
      expect(screen.queryByText(consentHint())).not.toBeInTheDocument()
      expect(container.querySelector('[data-row-part="header"]')).toBeNull()

      await user.click(screen.getByRole('button', { name: new RegExp(i18n.t('contactDetail.contactPoints.addEmail'), 'i') }))
      await user.type(container.querySelector<HTMLInputElement>('input[type="email"]')!, 'anna@example.ch')
      await user.click(screen.getByRole('button', { name: i18n.t('contactDetail.contactPoints.save') }))

      await waitFor(() => expect(screen.getByText(labelHint())).toBeInTheDocument())
      expect(screen.getByText(consentHint())).toBeInTheDocument()
      expect(container.querySelector('[data-row-part="header"] [data-field-hint]')).not.toBeNull()
      // The row's label input is described by the hint it now has.
      const labelInput = screen.getByRole('textbox', { name: i18n.t('contactDetail.contactPoints.labelColumn') })
      expect(labelInput).toHaveAccessibleDescription(labelHint())
    })
  }
})
