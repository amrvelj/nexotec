// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { act, cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status } from '../../../test/fakeBackend'
import type { SalesOfferRead } from '../../../api/types'
import { OfferCreateRedirectPage, OfferDetailContent } from './OfferDetailPage'

// KAN-266 — `/sales/offers/new` creates its offer under an Idempotency-Key,
// once per visit; the offer's copy carries a key and a successful copy
// retires it.

const OFFER = { id: 'o1', offerNumber: 'O-000001', status: 'open', version: 2, vehicleLabel: 'Seat Leon' } as unknown as SalesOfferRead

function install() {
  let copies = 0
  return installFakeBackend([
    { method: 'POST', match: /^\/sales\/offers$/, handler: () => ({ __status: 201, body: { ...OFFER, id: 'o9', status: 'draft' } }) },
    { method: 'GET', match: /^\/sales\/offers\/o1$/, handler: () => OFFER },
    { match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/sales\/offers\/o1\/versions$/, handler: () => ({ items: [] }) },
    {
      method: 'POST',
      match: /^\/sales\/offers\/o1\/copy$/,
      handler: () => {
        copies += 1
        return { __status: 201, body: { ...OFFER, id: `copy-${copies}`, status: 'draft', version: 1 } }
      },
    },
  ])
}

afterEach(() => cleanup())

describe('OfferCreateRedirectPage — one create per visit, under a key (KAN-266)', () => {
  it('sends one keyed POST and opens the new offer, under StrictMode too', async () => {
    const backend = install()
    renderWithProviders(
      <Routes>
        <Route path="/sales/offers/new" element={<OfferCreateRedirectPage />} />
        <Route path="/sales/offers/:id" element={<p>offer opened</p>} />
      </Routes>,
      { route: '/sales/offers/new', strictMode: true },
    )

    expect(await screen.findByText('offer opened')).toBeInTheDocument()
    const creates = backend.callsTo(/^\/sales\/offers$/, 'POST')
    expect(creates).toHaveLength(1)
    expect(creates[0].headers.get('Idempotency-Key')).toBeTruthy()
    expect(creates[0].body).toEqual({ reuseEmpty: true }) // KAN-1816: the user's own empty offer, if there is one
  })
})

describe('OfferDetailContent — the copy carries a key (KAN-266)', () => {
  it('two copies of the same offer are two submissions, each under its own key', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderWithProviders(<OfferDetailContent offerId="o1" embedded />)

    const copy = await screen.findByRole('button', { name: i18n.t('offerDetail.actions.copy') })
    await user.click(copy)
    await waitFor(() => expect(backend.callsTo(/\/copy$/, 'POST')).toHaveLength(1))
    await waitFor(() => expect(copy).toBeEnabled())
    await user.click(copy)
    await waitFor(() => expect(backend.callsTo(/\/copy$/, 'POST')).toHaveLength(2))

    const [first, second] = backend.callsTo(/\/copy$/, 'POST').map((call) => call.headers.get('Idempotency-Key'))
    expect(first).toBeTruthy()
    expect(second).toBeTruthy()
    expect(second).not.toBe(first)
  })
})

// KAN-1820 — the banner names the document on screen: here the offer, on a contract the contract.
describe('OfferDetailContent — the car changed in stock after the offer was sent', () => {
  it('says that this offer keeps its car', async () => {
    installFakeBackend([
      { method: 'GET', match: /^\/sales\/offers\/o1$/, handler: () => ({ ...OFFER, vehicleChangedAt: '2026-12-20T10:00:00Z', vehicleChangedFields: ['listPrice'] }) },
      { match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/sales\/offers\/o1\/versions$/, handler: () => ({ items: [] }) },
    ])
    renderWithProviders(<OfferDetailContent offerId="o1" embedded />)

    const banner = await screen.findByTestId('vehicle-changed-banner')
    expect(banner).toHaveTextContent(i18n.t('offerWorkspace.vehicleChanged.readOnly'))
  })
})

// KAN-273 — a failed create or copy says so; its retry carries the same key.
describe('OfferDetailPage — a failed create or copy says so and keeps its key (KAN-273)', () => {
  afterEach(async () => {
    await i18n.changeLanguage('de')
  })

  it('/sales/offers/new shows a failed create instead of an endless loader, and Retry reuses the key', async () => {
    const user = userEvent.setup()
    let attempts = 0
    const backend = installFakeBackend([
      {
        method: 'POST',
        match: /^\/sales\/offers$/,
        handler: () => {
          attempts += 1
          if (attempts === 1) return status(503, { error: { code: 'unavailable', message: 'Number range unavailable', details: null } })
          return status(201, { ...OFFER, id: 'o9', status: 'draft' })
        },
      },
    ])
    renderWithProviders(
      <Routes>
        <Route path="/sales/offers/new" element={<OfferCreateRedirectPage />} />
        <Route path="/sales/offers/:id" element={<p>offer opened</p>} />
      </Routes>,
      { route: '/sales/offers/new', strictMode: true },
    )

    expect((await screen.findByRole('alert')).textContent).toContain(i18n.t('common.requestFailed'))
    expect(backend.callsTo(/^\/sales\/offers$/, 'POST')).toHaveLength(1)

    await user.click(screen.getByRole('button', { name: i18n.t('common.retry') }))
    expect(await screen.findByText('offer opened')).toBeInTheDocument()

    const [failedKey, retryKey] = backend.callsTo(/^\/sales\/offers$/, 'POST').map((call) => call.headers.get('Idempotency-Key'))
    expect(failedKey).toBeTruthy()
    expect(retryKey).toBe(failedKey)
  })

  it('a dropped create says that the offer may be there, not that it failed (KAN-1719)', async () => {
    await i18n.changeLanguage('it')
    const backend = installFakeBackend([
      {
        method: 'POST',
        match: /^\/sales\/offers$/,
        handler: () => {
          throw new TypeError('Failed to fetch')
        },
      },
    ])
    renderWithProviders(<OfferCreateRedirectPage />, { route: '/sales/offers/new' })

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toBe(i18n.t('common.noAnswer.write'))

    // Switching the UI language rewords the failure; only Retry sends again.
    await act(async () => {
      await i18n.changeLanguage('fr')
    })
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain(i18n.t('common.noAnswer.write')))
    expect(backend.callsTo(/^\/sales\/offers$/, 'POST')).toHaveLength(1)
  })

  it('a dropped copy shows a translated message, and the retry reuses the key', async () => {
    await i18n.changeLanguage('fr')
    const user = userEvent.setup()
    let attempts = 0
    const backend = installFakeBackend([
      { method: 'GET', match: /^\/sales\/offers\/o1$/, handler: () => OFFER },
      { match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/sales\/offers\/o1\/versions$/, handler: () => ({ items: [] }) },
      {
        method: 'POST',
        match: /^\/sales\/offers\/o1\/copy$/,
        handler: () => {
          attempts += 1
          if (attempts === 1) throw new TypeError('Failed to fetch')
          return status(201, { ...OFFER, id: 'copy-1', status: 'draft', version: 1 })
        },
      },
    ])
    renderWithProviders(<OfferDetailContent offerId="o1" embedded />)

    const copy = await screen.findByRole('button', { name: i18n.t('offerDetail.actions.copy') })
    await user.click(copy)
    expect((await screen.findByRole('alert')).textContent).toBe(i18n.t('common.noAnswer.write'))
    await waitFor(() => expect(copy).toBeEnabled())

    await user.click(copy)
    await waitFor(() => expect(backend.callsTo(/\/copy$/, 'POST')).toHaveLength(2))
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull())

    const [failedKey, retryKey] = backend.callsTo(/\/copy$/, 'POST').map((call) => call.headers.get('Idempotency-Key'))
    expect(failedKey).toBeTruthy()
    expect(retryKey).toBe(failedKey)
  })
})

// KAN-495 — the sent offer passes its live contract to the documents section:
// «Dokument erzeugen» is disabled before the click and says why.
describe('OfferDetailContent — an offer with a live contract generates no document (KAN-495)', () => {
  it('reads liveContractNumber from the offer', async () => {
    installFakeBackend([
      { method: 'GET', match: /^\/sales\/offers\/o1$/, handler: () => ({ ...OFFER, liveContractId: 'k3', liveContractNumber: 'C-000003' }) },
      { match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/sales\/offers\/o1\/versions$/, handler: () => ({ items: [] }) },
    ])
    renderWithProviders(<OfferDetailContent offerId="o1" embedded />)

    expect(await screen.findByRole('button', { name: i18n.t('salesDocuments.generate') })).toBeDisabled()
    expect(screen.getByText(i18n.t('salesDocuments.liveContract', { contractNumber: 'C-000003' }))).toBeInTheDocument()
  })
})

// KAN-1002 — the sent or cancelled offer's header says its state, as the
// contract detail's does (SalesStatusBadge), in the UI language.
describe('OfferDetailContent — the header carries the offer status badge (KAN-1002)', () => {
  afterEach(async () => {
    await i18n.changeLanguage('de')
  })

  function installOffer(offerStatus: 'open' | 'cancelled') {
    installFakeBackend([
      { method: 'GET', match: /^\/sales\/offers\/o1$/, handler: () => ({ ...OFFER, status: offerStatus }) },
      { match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/sales\/offers\/o1\/versions$/, handler: () => ({ items: [] }) },
    ])
  }

  it.each([
    ['cancelled', 'de', 'Storniert'],
    ['open', 'de', 'Offen'],
  ] as const)('a %s offer shows its status in %s', async (offerStatus, language, expected) => {
    await i18n.changeLanguage(language)
    installOffer(offerStatus)
    renderWithProviders(<OfferDetailContent offerId="o1" embedded />)

    expect(await screen.findByText(expected)).toBeInTheDocument()
    expect(screen.getByText(i18n.t('salesEnums.entityType.offer'))).toBeInTheDocument()
  })

  it.each(['fr', 'it', 'en'] as const)('a cancelled offer says so in %s', async (language) => {
    await i18n.loadLanguages(language)
    await i18n.changeLanguage(language)
    installOffer('cancelled')
    renderWithProviders(<OfferDetailContent offerId="o1" embedded />)

    const label = i18n.getFixedT(language)('salesEnums.dealStatus.cancelled')
    expect(label).not.toBe('salesEnums.dealStatus.cancelled')
    expect(await screen.findByText(label)).toBeInTheDocument()
  })
})
