// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MantineProvider } from '@mantine/core'
import { testTheme } from '../../../../test/testTheme'
import i18n from '../../../../i18n'
import { DetailStateNotice } from './DetailStateNotice'
import { detailStateLabelKey } from './detailState'

// KAN-933 (Anto, 2026-12-15, Q2 A): a detail the provider refused with its
// own 403 reads «Abfrage vom Anbieter abgelehnt», never «Nicht in Ihrem
// Vertrag»: auto-i's 403 is no licence statement (ADR-251). Only a detail
// whose option is recorded as not granted (`entitlement_absent`, nothing sent)
// keeps the contract's reading.

const LANGUAGES = ['de', 'fr', 'it', 'en'] as const

afterEach(async () => {
  await i18n.changeLanguage('de')
})

function renderNotice(note: string | null) {
  return render(
    <MantineProvider theme={testTheme}>
      <DetailStateNotice detail="tyreSpecs" state={{ state: 'notInContract', loadedAt: '2026-12-01T10:00:00Z', note }} />
    </MantineProvider>,
  )
}

describe('KAN-933: a provider 403 on a catalogue detail', () => {
  it.each(LANGUAGES)('reads as the provider\'s refusal, not as the contract, in %s', async (lng) => {
    await i18n.changeLanguage(lng)
    renderNotice('ProviderNotEntitledError')
    const notice = screen.getByTestId('detail-state-tyreSpecs')
    expect(notice).toHaveTextContent(i18n.t('configurator.details.providerRefused.title'))
    expect(notice).toHaveTextContent(i18n.t('configurator.details.providerRefused.body'))
    expect(notice).not.toHaveTextContent(i18n.t('configurator.details.notInContract.title'))
    expect(i18n.t('configurator.details.providerRefused.title')).not.toBe(i18n.t('configurator.details.notInContract.title'))
  })

  it('says «Abfrage vom Anbieter abgelehnt» in German, as the catalogue browse does', () => {
    renderNotice('ProviderNotEntitledError')
    expect(screen.getByTestId('detail-state-tyreSpecs')).toHaveTextContent('Abfrage vom Anbieter abgelehnt')
    expect(i18n.t('configurator.details.providerRefused.title')).toBe(i18n.t('catalogueBrowse.notInContract.refusedTitle'))
  })

  it('keeps «Nicht in Ihrem Vertrag» where the option is recorded as not granted and nothing was sent', () => {
    renderNotice('entitlement_absent')
    const notice = screen.getByTestId('detail-state-tyreSpecs')
    expect(notice).toHaveTextContent('Nicht in Ihrem Vertrag')
    expect(notice).not.toHaveTextContent('Abfrage vom Anbieter abgelehnt')
  })

  it('names the refusal in the reload and energy-label state line too', () => {
    expect(i18n.t(detailStateLabelKey({ state: 'notInContract', note: 'ProviderNotEntitledError' }))).toBe('Vom Anbieter abgelehnt')
    expect(i18n.t(detailStateLabelKey({ state: 'notInContract', note: 'entitlement_absent' }))).toBe('Nicht in Ihrem Vertrag')
    expect(i18n.t(detailStateLabelKey({ state: 'unavailable', note: null }))).toBe(i18n.t('configurator.details.state.unavailable'))
  })
})

// The other features that catch the provider's 403 keep their API reasons and
// change only their text: the valuation's quote (409 `not_entitled`), its
// residual table (`not_in_contract`), identification (VIN, plate lookup, the
// vehicle query) and the caption refresh (409 `not_entitled`, common reason).
const REFUSAL_TEXTS: Record<string, string> = {
  'valuationCreate.quote.notInContract': 'valuation quote',
  'valuationQuote.residualState.not_in_contract': 'residual table',
  'configurator.identify.notes.vin_decode_not_entitled': 'VIN identification',
  'configurator.identify.notes.plate_lookup_not_entitled': 'plate lookup',
  'configurator.identify.notes.provider_not_entitled': 'vehicle identification',
  'apiRefusal.reasons.not_entitled': 'caption refresh',
}

const CONTRACT_WORDS: Record<(typeof LANGUAGES)[number], RegExp> = {
  de: /Vertrag|freigeschaltet/,
  fr: /contrat|activé/,
  it: /contratto|abilitat|attivat/,
  en: /contract|enabled/,
}
const REFUSED_WORDS: Record<(typeof LANGUAGES)[number], RegExp> = {
  de: /vom Anbieter abgelehnt/i,
  fr: /refusée? par le fournisseur/i,
  it: /rifiutat[ao] dal fornitore/i,
  en: /refused by the provider/i,
}

describe('KAN-933: the other features read a provider 403 as its refusal', () => {
  it.each(LANGUAGES)('in %s', async (lng) => {
    await i18n.changeLanguage(lng)
    for (const [key, where] of Object.entries(REFUSAL_TEXTS)) {
      expect(i18n.exists(key), `${key} (${where})`).toBe(true)
      const text = i18n.t(key)
      expect(text, `${where}: ${text}`).toMatch(REFUSED_WORDS[lng])
      expect(text, `${where}: ${text}`).not.toMatch(CONTRACT_WORDS[lng])
    }
  })
})

// Where nothing was sent (the option is not recorded as granted: ADR-113 reads `vin` and
// `bewertung` strictly), the screen keeps the contract's words — it never blames the provider for
// a request it never received (the review of 2026-12-17).
const NOT_SENT_TEXTS: Record<string, string> = {
  'valuationCreate.quote.notGranted': 'valuation quote, not sent',
  'configurator.identify.notes.vin_decode_not_granted': 'VIN identification, not sent',
  'configurator.identify.notes.plate_lookup_not_granted': 'plate lookup, not sent',
  'configurator.identify.notes.provider_not_granted': 'vehicle identification, not sent',
}

describe('KAN-933: a request that was never sent is not read as the provider\'s refusal', () => {
  it.each(LANGUAGES)('in %s', async (lng) => {
    await i18n.changeLanguage(lng)
    for (const [key, where] of Object.entries(NOT_SENT_TEXTS)) {
      expect(i18n.exists(key), `${key} (${where})`).toBe(true)
      const text = i18n.t(key)
      expect(text, `${where}: ${text}`).not.toMatch(REFUSED_WORDS[lng])
      expect(text, `${where}: ${text}`).toMatch(CONTRACT_WORDS[lng])
    }
  })
})
