// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { waitFor } from '@testing-library/react'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { LegalDocument } from '../../../pages/legal/LegalDocument'
import { AuthScreen } from './AuthScreen'

// KAN-924 — the screens outside the signed-in shell name themselves in the
// browser tab too: the sign-in screens through `AuthScreen`, the legal pages
// through `LegalDocument`.

afterEach(async () => {
  await i18n.changeLanguage('de')
  document.title = ''
})

describe('the tab title outside the signed-in shell (KAN-924)', () => {
  for (const lng of ['de', 'fr', 'it', 'en'] as const) {
    it(`a sign-in screen and a legal page name themselves and «Nexotec» (${lng})`, async () => {
      await i18n.changeLanguage(lng)
      installFakeBackend([])
      const login = i18n.t('auth.login.title')
      const { unmount } = renderWithProviders(<AuthScreen title={login}>{null}</AuthScreen>)
      await waitFor(() => expect(document.title).toBe(`${login} · Nexotec`))
      unmount()

      const terms = i18n.t('legal.terms.title')
      renderWithProviders(<LegalDocument title={terms} sections={[]} />)
      await waitFor(() => expect(document.title).toBe(`${terms} · Nexotec`))
    })
  }
})
