// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status } from '../../../test/fakeBackend'
import { contact } from '../../../test/fixtures'
import { OfferWorkspacePage } from './OfferWorkspacePage'

// KAN-1331 (ADR-063): the seller confirms the document he reviewed. The page reads the offer again
// while the document is on screen (a return to the tab is enough), so «Bestätigen» sent the version
// of a price that is not on it, and the offer went out with it.

const OFFER = {
  id: 'o1', offerNumber: 'O-000001', status: 'draft', contactId: 'cust-1', contactLabel: 'Hans Muster', vehicleSource: 'manual',
  vehicleLabel: 'Opel Corsa', manualBasePrice: '18000.00', basePrice: '18000.00', grossPrice: '18000.00', payable: '18000.00',
  vehicleSnapshotFrozenAt: '2026-12-01T08:00:00Z', containers: [], version: 4,
}

const text = (key: string) => i18n.t(`offerWorkspace.generate.${key}`)

describe('«Offerte generieren»: a colleague changes the offer while its document is reviewed', () => {
  it.each([true, false])('is refused until the document is built again (page read it again: %s)', async (seen) => {
    let offer = OFFER
    // The changed offer takes its time to arrive: the refusal is said once it has.
    const readOffer = async () => {
      if (offer.version === 5) await new Promise((resolve) => setTimeout(resolve, 200))
      return offer
    }
    const printed: string[] = []
    const backend = installFakeBackend([
      { method: 'GET', match: /^\/sales\/offers\/o1$/, handler: readOffer },
      { method: 'GET', match: /^\/sales\/offers\/o1\/line-items$/, handler: () => ({ items: [] }) },
      { match: /^\/integrations\/capabilities\//, handler: () => ({ capabilityCode: 'x', granted: false }) },
      { match: /^\/contacts\/cust-1$/, handler: () => contact({ id: 'cust-1' }) },
      {
        // As the server: a document of the offer as it is, its version untouched.
        method: 'POST', match: /^\/sales\/offers\/o1\/documents$/,
        handler: () => ({ __status: 201, body: { id: `d${printed.push(offer.grossPrice)}`, version: printed.length, correspondenceLanguage: 'de' } }),
      },
      { method: 'GET', match: /^\/sales\/documents\/d\d\/pdf$/, handler: () => ({}) },
      {
        method: 'POST', match: /^\/sales\/offers\/o1\/finalize$/,
        handler: (req) => {
          if (req.headers.get('If-Match') !== String(offer.version))
            return status(409, { error: { code: 'conflict', message: 'stale', details: { currentVersion: offer.version } } })
          offer = { ...offer, status: 'open', version: offer.version + 1 }
          return offer
        },
      },
    ])
    const { queryClient } = renderWithProviders(
      <Routes>
        <Route path="/sales/offers/:id" element={<OfferWorkspacePage />} />
      </Routes>,
      { route: '/sales/offers/o1' },
    )
    const user = userEvent.setup()
    const versionsSent = () => backend.callsTo(/\/finalize$/, 'POST').map((call) => call.headers.get('If-Match'))
    await user.click(await screen.findByRole('button', { name: i18n.t('offerWorkspace.continue') }))
    await screen.findByRole('button', { name: text('confirm') })

    offer = { ...offer, grossPrice: '9000.00', payable: '9000.00', version: 5 }
    if (seen) await act(() => queryClient.refetchQueries({ queryKey: ['sales-offer', 'o1'] }))
    await user.click(screen.getByRole('button', { name: text('confirm') }))

    expect(await screen.findByText(text('changedMeanwhile'))).toBeInTheDocument()
    expect(offer.status).toBe('draft')
    expect(versionsSent()).toEqual(['4'])

    // Built again it shows the price as it now is, and that one can be confirmed.
    await user.click(screen.getByRole('button', { name: text('regenerate') }))
    await user.click(await screen.findByRole('button', { name: text('confirm') }))
    await waitFor(() => expect(offer.status).toBe('open'))
    expect(versionsSent()).toEqual(['4', '5'])
    expect(printed).toEqual(['18000.00', '9000.00'])
  })
})
