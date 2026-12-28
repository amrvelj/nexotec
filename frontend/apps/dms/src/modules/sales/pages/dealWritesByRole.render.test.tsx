// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_GATED_CAPABILITIES, installFakeBackend, readerSession } from '../../../test/fakeBackend'
import type { SalesOfferRead } from '../../../api/types'
import { buildDealRowActions, type DealRowMenuTarget } from '../components/dealRowMenu'
import { OfferDetailPage } from './OfferDetailPage'

// KAN-1649 (ADR-104) — «Übernehmen», the seller and «Dokument erzeugen» write the deal, so each asks
// that deal's own right: an offer's `sales_offers`, a contract's `sales_contracts`.

const t = (key: string) => i18n.t(key)

describe('a deal row menu (KAN-1649)', () => {
  const row = (entityType: 'offer' | 'contract') =>
    ({ entityType, status: entityType === 'offer' ? 'open' : 'pending', offerId: 'o1', contractId: entityType === 'contract' ? 'k1' : null }) as DealRowMenuTarget
  const entries = (entityType: 'offer' | 'contract', canWriteOffers: boolean, canWriteContracts: boolean) => {
    const menu = buildDealRowActions(t, row(entityType), {
      currentUserId: 'u-1', onOpen: () => {}, onTakeOver: () => {}, creatingContract: false, onCreateContract: () => {},
      canCreateContract: canWriteContracts, canWriteOffers, canWriteContracts,
    })
    return Object.values(menu).flatMap((group) => (group ?? []).map((action: { label: string }) => action.label))
  }

  it.each([
    ['offer', true, false, true],
    ['offer', false, true, false],
    ['contract', false, true, true],
    ['contract', true, false, false],
  ] as const)('%s with offers=%s contracts=%s: «Übernehmen» %s', (entityType, offers, contracts, offered) => {
    expect(entries(entityType, offers, contracts).includes(t('dealOwner.takeOver'))).toBe(offered)
  })

  it('is «Öffnen» alone for a role that writes neither', () => {
    expect(entries('offer', false, false)).toEqual([t('salesList.rowActions.open')])
    expect(entries('contract', false, false)).toEqual([t('salesList.rowActions.open')])
  })
})

describe('a sent offer (KAN-1649)', () => {
  const OFFER = {
    id: 'o1', offerNumber: 'O-000001', status: 'open', version: 2, vehicleLabel: 'Seat Leon',
    ownerUserId: 'u-7', ownerLabel: 'Sara Seller',
  } as unknown as SalesOfferRead

  const open = async (writable: string[]) => {
    installFakeBackend([
      readerSession({}, { writableCapabilities: writable }),
      { method: 'GET', match: /^\/sales\/offers\/o1$/, handler: () => OFFER },
      { match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/sales\/offers\/o1\/versions$/, handler: () => ({ items: [] }) },
      { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [{ id: 'u-7', label: 'Sara Seller' }] }) },
    ])
    renderWithProviders(
      <Routes>
        <Route path="/sales/offers/:id" element={<OfferDetailPage />} />
      </Routes>,
      { route: '/sales/offers/o1' },
    )
    await screen.findByText('O-000001')
    await screen.findByText(t('salesDocuments.empty'))
  }

  it('offers the seller, the take-over and a new document with the right', async () => {
    await open(ALL_GATED_CAPABILITIES)
    expect(screen.getByRole('button', { name: t('salesDocuments.generate') })).toBeTruthy()
    expect(screen.getByRole('textbox', { name: t('dealOwner.label') })).toBeTruthy()
    await userEvent.click(screen.getByRole('button', { name: t('common.moreActions') }))
    await waitFor(() => expect(screen.getByRole('menuitem', { name: new RegExp(t('dealOwner.takeOver')) })).toBeTruthy())
  })

  it('says the seller and offers none of them without it', async () => {
    await open([])
    expect(screen.queryByRole('button', { name: t('salesDocuments.generate') })).toBeNull()
    expect(screen.queryByRole('textbox')).toBeNull()
    expect(screen.getByTestId('deal-owner').textContent).toContain('Sara Seller')
    expect(screen.queryByRole('button', { name: t('common.moreActions') })).toBeNull()
  })

  it('generates no offer document for a role that may write contracts only', async () => {
    await open(['sales_contracts'])
    expect(screen.queryByRole('button', { name: t('salesDocuments.generate') })).toBeNull()
  })
})
