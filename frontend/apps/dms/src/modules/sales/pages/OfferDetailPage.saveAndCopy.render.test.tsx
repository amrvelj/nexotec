// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes, useLocation } from 'react-router-dom'
import { act, cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status, unansweredFakeRequests } from '../../../test/fakeBackend'
import { contact } from '../../../test/fixtures'
import { OfferDetailPage } from './OfferDetailPage'

// KAN-1564 (FR-S-23) on the real page: the workspace stands only while the offer is a draft, so the
// review dialog must not hand the page the saved offer before its copy has answered. A refused copy
// is said in the dialog, with «Erneut kopieren»; a copy made opens the new draft.

const OFFER = {
  id: 'o1', offerNumber: null, status: 'draft', contactId: 'cust-1', contactLabel: 'Hans Muster', vehicleSource: 'manual',
  vehicleLabel: 'Opel Corsa', manualBasePrice: '18000.00', basePrice: '18000.00', grossPrice: '18000.00', payable: '18000.00',
  vehicleSnapshotFrozenAt: '2026-12-01T08:00:00Z', containers: [], version: 4,
}
const COPY = { ...OFFER, id: 'o2', version: 1, copiedFromOfferId: 'o1' }
const text = (key: string) => i18n.t(`offerWorkspace.generate.${key}`)

let where = ''
function Where() {
  where = useLocation().pathname
  return null
}

function setup({ failFirstCopy }: { failFirstCopy: boolean }) {
  let offer: Record<string, unknown> = OFFER
  let copies = 0
  return installFakeBackend([
    { method: 'GET', match: /^\/sales\/offers\/o1$/, handler: () => offer },
    { method: 'GET', match: /^\/sales\/offers\/o2$/, handler: () => COPY },
    { method: 'GET', match: /^\/sales\/offers\/o[12]\/line-items$/, handler: () => ({ items: [] }) },
    { match: /^\/integrations\/capabilities\//, handler: () => ({ capabilityCode: 'x', granted: false }) },
    { match: /^\/contacts\/cust-1$/, handler: () => contact({ id: 'cust-1' }) },
    { method: 'POST', match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ __status: 201, body: { id: 'd1', version: 1, correspondenceLanguage: 'de' } }) },
    { method: 'GET', match: /^\/sales\/documents\/d1\/pdf$/, handler: () => ({}) },
    {
      method: 'POST',
      match: /^\/sales\/offers\/o1\/finalize$/,
      handler: () => {
        offer = { ...offer, status: 'open', offerNumber: 'O-000009', version: 5 }
        return offer
      },
    },
    {
      method: 'POST',
      match: /^\/sales\/offers\/o1\/copy$/,
      handler: () => {
        copies += 1
        if (failFirstCopy && copies === 1) return status(503, { error: { code: 'unavailable', message: 'Service unavailable', details: null } })
        return { __status: 201, body: COPY }
      },
    },
  ])
}

function renderPage() {
  renderWithProviders(
    <>
      <Where />
      <Routes>
        <Route path="/sales/offers/:id" element={<OfferDetailPage />} />
      </Routes>
    </>,
    { route: '/sales/offers/o1' },
  )
  return userEvent.setup()
}

afterEach(async () => {
  await waitFor(() => expect(unansweredFakeRequests()).toEqual([]))
  await act(() => new Promise((resolve) => setTimeout(resolve, 0)))
  cleanup()
})

describe('OfferDetailPage — «Bestätigen und kopieren» (KAN-1564)', () => {
  it('a refused copy is said in the dialog, and «Erneut kopieren» makes it under the same key', async () => {
    const backend = setup({ failFirstCopy: true })
    const user = renderPage()

    await user.click(await screen.findByRole('button', { name: i18n.t('offerWorkspace.continue') }))
    await user.click(await screen.findByRole('button', { name: text('confirmAndCopy') }))

    expect(await screen.findByText(text('copyError'))).toBeInTheDocument()
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(where).toBe('/sales/offers/o1')

    await user.click(screen.getByRole('button', { name: text('copyAgain') }))
    await waitFor(() => expect(where).toBe('/sales/offers/o2'))
    const [first, retry] = backend.callsTo(/\/copy$/, 'POST')
    expect(retry.headers.get('Idempotency-Key')).toBe(first.headers.get('Idempotency-Key'))
    expect(backend.callsTo(/\/finalize$/, 'POST')).toHaveLength(1)
  })

  it('a copy made opens the new draft', async () => {
    setup({ failFirstCopy: false })
    const user = renderPage()

    await user.click(await screen.findByRole('button', { name: i18n.t('offerWorkspace.continue') }))
    await user.click(await screen.findByRole('button', { name: text('confirmAndCopy') }))

    await waitFor(() => expect(where).toBe('/sales/offers/o2'))
  })
})
