// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import type { SalesOfferRead } from '../../../api/types'
import { OfferDetailPage } from './OfferDetailPage'
import { SalesListPage } from './SalesListPage'

// KAN-1695 — an offer takes its number when it is generated: a draft has none, nor has a draft that
// was cancelled. Every screen that names an offer by its number reads well without one.

vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize()
    return {
      getVirtualItems: () => Array.from({ length: count }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
    }
  },
}))

const OFFER = {
  id: 'o1', offerNumber: null, status: 'draft', contactId: null, contactLabel: null, vehicleSource: null,
  stockItemId: null, vehicleLabel: null, tradeInVehicleId: null, tradeInConfigurationId: null, tradeInLabel: null,
  tradeInVin: null, tradeInValuationId: null, tradeInValue: null, containers: [], version: 4,
  leasingDownPayment: null, leasingTermMonths: null, leasingKmPerYear: null,
  liveContractId: null, liveContractNumber: null, ownerUserId: null, ownerLabel: null,
} as unknown as SalesOfferRead

function detail(status: 'draft' | 'cancelled') {
  installFakeBackend([
    { method: 'GET', match: /^\/sales\/offers\/o1$/, handler: () => ({ ...OFFER, status }) },
    { method: 'GET', match: /^\/sales\/offers\/o1\/line-items$/, handler: () => ({ items: [] }) },
    { method: 'GET', match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
    { method: 'GET', match: /^\/sales\/offers\/o1\/versions$/, handler: () => ({ items: [] }) },
    { method: 'GET', match: /^\/integrations\/capabilities\//, handler: () => ({ capabilityCode: 'x', granted: false }) },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/sales/offers/:id" element={<OfferDetailPage />} />
    </Routes>,
    { route: '/sales/offers/o1' },
  )
}

async function ask(user: ReturnType<typeof userEvent.setup>, action: string) {
  await user.click(await screen.findByRole('button', { name: i18n.t('common.moreActions') }))
  await user.click(await screen.findByRole('menuitem', { name: new RegExp(i18n.t(action)) }))
  return screen.findByRole('dialog')
}

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('an offer without a number (KAN-1695)', () => {
  it.each([
    ['de', 'Entwurf', 'Offerte stornieren?'],
    ['fr', 'Brouillon', "Annuler l'offre ?"],
    ['it', 'Bozza', "Annullare l'offerta?"],
    ['en', 'Draft', 'Cancel offer?'],
  ])('%s: a draft’s header says «%s» alone, and its dialog asks «%s»', async (language, state, question) => {
    const user = userEvent.setup()
    await i18n.changeLanguage(language)
    detail('draft')

    expect(await screen.findByText(state)).toBeInTheDocument()
    expect(within(await ask(user, 'offerDetail.actions.cancel')).getByText(question)).toBeInTheDocument()
  })

  it('a cancelled draft’s page says «Ohne Nummer», and the delete asks without one', async () => {
    const user = userEvent.setup()
    detail('cancelled')

    expect(await screen.findByText('Ohne Nummer')).toBeInTheDocument()
    expect(within(await ask(user, 'offerDetail.actions.delete')).getByText('Offerte löschen?')).toBeInTheDocument()
  })

  it('its row in the Sales list says «Ohne Nummer»', async () => {
    const row = {
      id: 'o1', entityType: 'offer', number: null, status: 'cancelled', offerId: 'o1', offerNumber: null,
      contractId: null, contractNumber: null, contactId: null, contactLabel: 'Ursula Vogt', contactLocality: null,
      vehicleLabel: 'VW Golf', ownerUserId: null, ownerLabel: null, grossPrice: '25000.00', margin: null,
      documentsCount: 0, createdAt: '2026-12-01T10:00:00Z', updatedAt: '2026-12-02T10:00:00Z',
    }
    installFakeBackend([
      { match: /^\/sales\/deals$/, handler: () => ({ items: [row], nextCursor: null, total: 1, totalIsEstimate: false }) },
    ])
    renderWithProviders(
      <Routes>
        <Route path="/sales" element={<SalesListPage />} />
      </Routes>,
      { route: '/sales' },
    )

    expect(await screen.findByText('Ursula Vogt')).toBeInTheDocument()
    expect(screen.getByText('Ohne Nummer')).toBeInTheDocument()
  })
})
