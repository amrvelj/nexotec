// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { screen } from '@testing-library/react'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { DetailStateNotice } from './DetailStateNotice'

// KAN-1221 (Anto, 2026-12-21, option A): since KAN-918 a connection test no longer writes
// `granted = false`, and KAN-933 removed the old probe rows, so a detail stored as
// `entitlement_absent` comes only from a licence option a person entered as not licensed
// (`EntitlementSource.DECLARED`). Its texts said a connection test found it; they now name what
// happened — «als nicht lizenziert eingetragen» — and that it loads once entered as licensed.

const LANGUAGES = ['de', 'fr', 'it', 'en'] as const
// What the texts said before, in each language: a test of the connection found the option.
const CONNECTION_TEST = /Verbindung|connexion|connessione|connection test/i

describe('a detail whose option is entered as not licensed says so (KAN-1221)', () => {
  it('reads «als nicht lizenziert eingetragen», and names no connection test', () => {
    installFakeBackend([])
    renderWithProviders(
      <DetailStateNotice detail="tyreSpecs" state={{ state: 'notInContract', note: 'entitlement_absent' }} hasProviderConnection />,
    )
    const notice = screen.getByTestId('detail-state-tyreSpecs')
    expect(notice).toHaveTextContent('Nicht in Ihrem Vertrag')
    expect(notice).toHaveTextContent('Diese Option ist als nicht lizenziert eingetragen; auto-i-dat wurde nicht angefragt.')
    expect(notice).toHaveTextContent('Sobald sie als lizenziert eingetragen ist, werden sie beim nächsten Öffnen geladen.')
    expect(notice.textContent).not.toMatch(CONNECTION_TEST)
  })

  it.each(LANGUAGES)('in %s neither text credits a connection test', async (lng) => {
    await i18n.loadLanguages(lng)
    const t = i18n.getFixedT(lng)
    for (const key of ['configurator.details.notes.entitlementAbsent', 'configurator.details.notInContract.body']) {
      const text = t(key)
      expect(text, key).not.toBe(key)
      expect(text, `${lng} ${key}`).not.toMatch(CONNECTION_TEST)
    }
  })
})
