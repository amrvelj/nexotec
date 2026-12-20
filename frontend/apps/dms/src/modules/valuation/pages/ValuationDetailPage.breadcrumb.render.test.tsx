// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { waitFor } from '@testing-library/react'
import { BreadcrumbProvider, type BreadcrumbSegment } from '@nexotec/ui-kit'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status } from '../../../test/fakeBackend'
import { ValuationDetailPage } from './ValuationDetailPage'

// KAN-1256 (KAN-1251 follow-up): the valuation's breadcrumb never shows the route's id — a
// neutral «Bewertung» while it loads, is refused or is not found; its number once loaded.

const t = (key: string) => i18n.t(key)
const UUID_LIKE = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i
const RAW_ID = '01a290ef-1551-703a-b410-033015b80ff2'
const FALLBACK = 'valuationDetail.breadcrumbFallback'

const VALUATION = {
  id: RAW_ID, valuationNumber: 'B-000007', status: 'valid', source: 'manual', hasSignedContract: false,
  contactId: null, vehicleId: null, vehicleMake: 'Volkswagen', vehicleModel: 'Golf', vehicleTrim: null, vehicleVin: null,
  vehiclePlate: null, finalOffer: '18000.00', deductions: [], version: 1, validFrom: '2026-10-01T08:00:00Z',
  validUntil: '2026-10-31T08:00:00Z', vehicleFirstRegistration: null, createdAt: '2026-10-01T08:00:00Z',
  updatedAt: '2026-10-01T08:00:00Z',
}

function renderPage(answer: () => unknown) {
  installFakeBackend([{ method: 'GET', match: new RegExp(`^/valuations/${RAW_ID}$`), handler: answer }])
  const calls: string[][] = []
  renderWithProviders(
    <BreadcrumbProvider value={(segments: BreadcrumbSegment[]) => calls.push(segments.map((s) => (typeof s === 'string' ? s : s.label)))}>
      <Routes>
        <Route path="/valuations/:id" element={<ValuationDetailPage />} />
      </Routes>
    </BreadcrumbProvider>,
    { route: `/valuations/${RAW_ID}` },
  )
  return calls
}

const neverIds = (calls: string[][]) => expect(calls.flat().some((segment) => UUID_LIKE.test(segment))).toBe(false)
const settle = () => new Promise((resolve) => setTimeout(resolve, 50))

describe('the valuation page\'s breadcrumb (KAN-1256)', () => {
  it('while it loads: «Bewertung», never the id', async () => {
    const calls = renderPage(() => new Promise(() => {}))

    await waitFor(() => expect(calls.at(-1)).toEqual([t('shell.nav.valuations'), t(FALLBACK)]))
    neverIds(calls)
  })

  it.each([
    ['refused for the role', 403, 'forbidden'],
    ['not found', 404, 'not_found'],
  ])('%s: «Bewertung», never the id', async (_label, code, errorCode) => {
    const calls = renderPage(() => status(code, { error: { code: errorCode, message: 'No.' } }))

    await waitFor(() => expect(calls.at(-1)).toEqual([t('shell.nav.valuations'), t(FALLBACK)]))
    await settle()
    expect(calls.at(-1)).toEqual([t('shell.nav.valuations'), t(FALLBACK)])
    neverIds(calls)
  })

  it('loaded: its number', async () => {
    const calls = renderPage(() => VALUATION)

    await waitFor(() => expect(calls.at(-1)).toEqual([t('shell.nav.valuations'), 'B-000007']))
  })

  it.each(['de', 'fr', 'it', 'en'])('«%s» has the neutral word', async (lng) => {
    await i18n.loadLanguages(lng)
    expect(i18n.exists(FALLBACK, { lng })).toBe(true)
    expect(i18n.getFixedT(lng)(FALLBACK)).not.toBe(FALLBACK)
  })
})
