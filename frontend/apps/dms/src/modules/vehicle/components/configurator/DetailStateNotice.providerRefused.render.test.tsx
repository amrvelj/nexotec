// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { screen } from '@testing-library/react'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { DetailStateNotice } from './DetailStateNotice'
import { detailStateLabelKey } from './detailState'

// KAN-933 (Anto, 2026-12-15, Q2 A): what the provider refused with its own 403 reads «Abfrage vom
// Anbieter abgelehnt», as the catalogue browse already does (KAN-767): auto-i's public OpenAPI
// document describes no 403 as «not licensed» (ADR-251). A detail (by its note), the residual
// table and the caption refresh keep their API reason: only a 403 leads there. The valuation quote
// and identification's notes are also given with no call (a licence row not granted), so there the
// refusal has a reason of its own and the no-call reason keeps its wording.

const LANGUAGES = ['de', 'fr', 'it', 'en'] as const

describe('a provider 403 is its refusal, never «not in your contract» (KAN-933)', () => {
  it('a detail the provider refused reads «Abfrage vom Anbieter abgelehnt»', () => {
    installFakeBackend([])
    renderWithProviders(
      <DetailStateNotice detail="tyreSpecs" state={{ state: 'notInContract', note: 'ProviderNotEntitledError' }} hasProviderConnection />,
    )
    const notice = screen.getByTestId('detail-state-tyreSpecs')
    expect(notice).toHaveTextContent(i18n.t('catalogueBrowse.notInContract.refusedTitle'))
    expect(notice).toHaveTextContent(i18n.t('configurator.details.refused.body'))
    expect(notice).not.toHaveTextContent(i18n.t('configurator.details.notInContract.title'))
  })

  it('a detail the recorded licence row decided keeps «Nicht in Ihrem Vertrag»', () => {
    installFakeBackend([])
    renderWithProviders(
      <DetailStateNotice detail="tyreSpecs" state={{ state: 'notInContract', note: 'entitlement_absent' }} hasProviderConnection />,
    )
    const notice = screen.getByTestId('detail-state-tyreSpecs')
    expect(notice).toHaveTextContent(i18n.t('configurator.details.notInContract.title'))
    expect(notice).toHaveTextContent(i18n.t('configurator.details.notes.entitlementAbsent'))
  })

  it('the one-word state («Neu laden», «Energieetikette abrufen») names the refusal too', () => {
    expect(detailStateLabelKey({ state: 'notInContract', note: 'ProviderNotEntitledError' })).toBe('configurator.details.state.refused')
    expect(detailStateLabelKey({ state: 'notInContract', note: 'entitlement_absent' })).toBe('configurator.details.state.notInContract')
    expect(detailStateLabelKey({ state: 'unavailable', note: null })).toBe('configurator.details.state.unavailable')
  })

  it.each(LANGUAGES)('in %s every text a provider 403 reaches leads with the catalogue\'s refusal', async (lng) => {
    await i18n.loadLanguages(lng)
    const t = i18n.getFixedT(lng)
    const refused = t('catalogueBrowse.notInContract.refusedTitle')
    expect(t('configurator.details.refused.title')).toBe(refused)
    expect(t('configurator.details.state.refused')).toBe(refused)
    for (const key of [
      'valuationQuote.residualState.not_in_contract', // the residual table: set only on a 403
      'apiRefusal.reasons.not_entitled', // the caption refresh (409 not_entitled): only on a 403
      'apiRefusal.reasons.provider_refused',
      'valuationCreate.quote.refused', // the quote (409 provider_refused)
      'configurator.identify.notes.vin_decode_refused',
      'configurator.identify.notes.plate_lookup_refused',
      'configurator.identify.notes.provider_refused',
    ]) {
      expect(t(key), key).toMatch(new RegExp(`^${refused.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`))
    }
    for (const key of [
      // nothing was sent: a licence row that is not granted, never the provider's refusal
      'valuationCreate.quote.notInContract',
      'configurator.identify.notes.vin_decode_not_entitled',
      'configurator.identify.notes.plate_lookup_not_entitled',
      'configurator.identify.notes.provider_not_entitled',
    ]) {
      expect(t(key), key).not.toContain(refused)
    }
  })
})
