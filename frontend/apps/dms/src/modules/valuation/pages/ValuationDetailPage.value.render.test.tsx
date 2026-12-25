// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, within } from '@testing-library/react'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import type { ValuationRead } from '../../../api/types'
import { ValuationDetailPage } from './ValuationDetailPage'

// KAN-948 (Anto, 2026-12-25): the card «Bewertung» always shows the whole sum, Rohwert − Abzüge =
// «Wert nach Abzügen», so the hint under the offer names a figure on screen.

const VALUATION = {
  id: 'val-1', valuationNumber: 'B-000001', status: 'valid', source: 'manual', hasSignedContract: false,
  contactId: null, vehicleId: null, vehicleMake: 'VW', vehicleModel: 'Golf', vehicleTrim: null, vehicleVin: null,
  providerValue: '18500.00', finalOffer: '17000.00', deductions: [], version: 1, validFrom: '2026-10-01T08:00:00Z',
  validUntil: '2026-10-31T08:00:00Z', vehicleFirstRegistration: null, createdAt: '2026-10-01T08:00:00Z',
  updatedAt: '2026-10-01T08:00:00Z',
}
const HINT = 'Das Eintauschangebot darf vom Wert nach Abzügen abweichen — das ist die Verhandlung.'

/** The card's lines, «label|figure», in the order they stand on screen. */
async function card(over: object): Promise<string[]> {
  const valuation = { ...VALUATION, ...over } as unknown as ValuationRead
  installFakeBackend([{ method: 'GET', match: /^\/valuations\/val-1$/, handler: () => valuation }])
  renderWithProviders(
    <Routes>
      <Route path="/valuations/:id" element={<ValuationDetailPage />} />
    </Routes>,
    { route: '/valuations/val-1' },
  )
  const lines = await screen.findByTestId('valuation-value-lines')
  return [...lines.children].map((line) => [...line.children].map((cell) => cell.textContent).join('|') || String(line.textContent))
}

afterEach(async () => {
  cleanup()
  await i18n.changeLanguage('de')
})

describe('ValuationDetailPage — Rohwert, Abzüge, Wert nach Abzügen (KAN-948)', () => {
  it('without a deduction says «Abzüge keine» and the value after deductions equals the Rohwert', async () => {
    expect(await card({})).toEqual([
      "Rohwert|CHF 18'500.00",
      'Abzüge|keine',
      "Wert nach Abzügen|CHF 18'500.00",
      "Eintauschangebot|CHF 17'000.00",
      HINT,
    ])
  })

  it('with two deductions lists each and shows what is left', async () => {
    const deductions = [{ label: 'Bremsen vorne', amount: '600.00' }, { label: 'MFK', amount: '750.00' }]
    expect(await card({ deductions })).toEqual([
      "Rohwert|CHF 18'500.00",
      'Bremsen vorne|− CHF 600.00',
      'MFK|− CHF 750.00',
      "Wert nach Abzügen|CHF 17'150.00",
      "Eintauschangebot|CHF 17'000.00",
      HINT,
    ])
  })

  it.each([
    ['no Rohwert', { providerValue: null, deductions: [{ label: 'MFK', amount: '750.00' }] }, ['MFK|− CHF 750.00'], "CHF 17'000.00"],
    ['no Rohwert and no deduction', { providerValue: null }, ['Abzüge|keine'], "CHF 17'000.00"],
    ['a reader «ohne Preise»', { providerValue: null, finalOffer: null, deductions: [{ label: 'MFK', amount: null }] }, ['MFK|− —'], '—'],
  ])('%s reads «—», never CHF 0.00, and has no hint', async (_case, over, deductionLines, offer) => {
    expect(await card(over)).toEqual(['Rohwert|—', ...deductionLines, 'Wert nach Abzügen|—', `Eintauschangebot|${offer}`])
  })

  it.each([
    ['fr', 'Déductions', 'aucune', 'Valeur après déductions'],
    ['it', 'Detrazioni', 'nessuna', 'Valore dopo le detrazioni'],
    ['en', 'Deductions', 'none', 'Value after deductions'],
  ])('says it in %s', async (language, deductions, none, afterDeductions) => {
    await i18n.changeLanguage(language)
    const lines = await card({})
    expect(lines[1]).toBe(`${deductions}|${none}`)
    expect(lines[2].split('|')[0]).toBe(afterDeductions)
    expect(within(screen.getByTestId('valuation-value-lines')).queryByText(/valeur nette|valore netto|net value/i)).toBeNull()
  })
})
