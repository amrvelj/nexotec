// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import type { ValuationRead } from '../../../api/types'
import { ValuationDetailPage } from './ValuationDetailPage'

// KAN-928 — «Kontakt zuordnen»: a walk-in's valuation, made without a contact,
// gets its customer from the detail's overflow. Offered only to a session
// that may write `valuations` (hidden otherwise, KAN-430), and only while the
// valuation names no contact.

const WALK_IN = {
  id: 'val-1', valuationNumber: 'B-000009', status: 'valid', source: 'manual', hasSignedContract: false,
  contactId: null, contactLabel: null, vehicleId: null, vehicleMake: 'VW', vehicleModel: 'Golf', vehicleTrim: null,
  vehicleVin: 'WVWZZZ1KZAW928001', usedAt: null, finalOffer: '12000.00', deductions: [], version: 2,
  validFrom: '2026-12-01', validUntil: '2026-12-31T00:00:00Z', vehicleFirstRegistration: null,
  createdAt: '2026-12-01T00:00:00Z', updatedAt: '2026-12-01T00:00:00Z',
} as unknown as ValuationRead

const CONTACT = { id: 'c-1', contactNumber: 'K-000042', firstName: 'Didier', lastName: 'Perrin', companyName: null }

function session(writableCapabilities: string[]): FakeRoute {
  return {
    method: 'GET',
    match: /\/auth\/me$/,
    handler: () => ({
      user: { id: 'u-1', firstName: 'Mia', lastName: 'Muster', email: 'mia@example.ch', accessRoles: ['sales'], isDealerManager: false },
      activeDealership: { id: 'dealership-1', legalName: 'Test Motors AG' },
      memberships: [{ id: 'dealership-1', legalName: 'Test Motors AG' }],
      entitlements: ALL_ENTITLEMENTS,
      writableCapabilities,
    }),
  }
}

function install(writable: string[], valuation: ValuationRead = WALK_IN, { refuseWith }: { refuseWith?: string } = {}) {
  return installFakeBackend([
    session(writable),
    { method: 'GET', match: /^\/valuations\/val-1$/, handler: () => valuation },
    { method: 'GET', match: /^\/contacts$/, handler: () => ({ items: [CONTACT], nextCursor: null, total: 1, totalIsEstimate: false }) },
    {
      method: 'POST',
      match: /^\/valuations\/val-1\/contact$/,
      handler: () =>
        refuseWith
          ? status(409, { error: { code: 'conflict', message: 'Refused.', details: { reason: refuseWith, contactNumber: 'K-000042' } } })
          : { ...valuation, contactId: CONTACT.id, contactLabel: 'Didier Perrin', version: 3 },
    },
  ])
}

function renderPage() {
  renderWithProviders(
    <Routes>
      <Route path="/valuations/:id" element={<ValuationDetailPage />} />
    </Routes>,
    { route: '/valuations/val-1' },
  )
}

const attachItem = () => ({ name: new RegExp(i18n.t('valuationDetail.actions.attachContact')) })

async function openMenu(user: ReturnType<typeof userEvent.setup>) {
  await screen.findByText('B-000009')
  await user.click(screen.getByRole('button', { name: i18n.t('common.moreActions') }))
  await screen.findByRole('menuitem', { name: new RegExp(i18n.t('valuationDetail.actions.markUsed')) })
}

afterEach(() => cleanup())

describe('ValuationDetailPage — «Kontakt zuordnen» (KAN-928)', () => {
  it('picks a contact and attaches it with If-Match and an Idempotency-Key', async () => {
    const user = userEvent.setup()
    const backend = install(['valuations'])
    renderPage()

    await openMenu(user)
    await user.click(await screen.findByRole('menuitem', attachItem()))
    const dialog = await screen.findByRole('dialog')
    expect(dialog.textContent).toContain(i18n.t('valuationDetail.attachContactDialog.body', { number: 'B-000009' }))
    await user.type(screen.getByPlaceholderText(i18n.t('valuationDetail.attachContactDialog.search')), 'Perrin')
    await user.click(await screen.findByRole('option', { name: /Didier Perrin/ }))

    await waitFor(() => expect(backend.callsTo(/\/valuations\/val-1\/contact$/, 'POST')).toHaveLength(1))
    const [call] = backend.callsTo(/\/valuations\/val-1\/contact$/, 'POST')
    expect(call.headers.get('If-Match')).toBe('2')
    expect(call.headers.get('Idempotency-Key')).toBeTruthy()
    expect(call.body).toEqual({ contactId: 'c-1' })
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(await screen.findByText('Didier Perrin')).toBeTruthy()
  })

  it('says a refusal by its reason in the UI language and keeps the dialog open', async () => {
    const user = userEvent.setup()
    install(['valuations'], WALK_IN, { refuseWith: 'contact_do_not_contact' })
    renderPage()

    await openMenu(user)
    await user.click(await screen.findByRole('menuitem', attachItem()))
    await user.type(await screen.findByPlaceholderText(i18n.t('valuationDetail.attachContactDialog.search')), 'Perrin')
    await user.click(await screen.findByRole('option', { name: /Didier Perrin/ }))

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toBe(i18n.t('apiRefusal.reasons.contact_do_not_contact', { contactNumber: 'K-000042' }))
    expect(screen.getByRole('dialog')).toBeTruthy()
  })

  it('is hidden for a session that may not write valuations', async () => {
    const user = userEvent.setup()
    // Its vehicle: the one entry such a session keeps, since «Als verwendet markieren» asks the same
    // right (KAN-1649).
    install([], { ...WALK_IN, vehicleId: 'v-1' } as ValuationRead)
    renderPage()

    await screen.findByText('B-000009')
    await user.click(screen.getByRole('button', { name: i18n.t('common.moreActions') }))
    await screen.findByRole('menuitem', { name: new RegExp(i18n.t('valuationDetail.actions.openVehicle')) })
    expect(screen.queryByRole('menuitem', attachItem())).toBeNull()
  })

  it('is not offered once the valuation names a contact', async () => {
    const user = userEvent.setup()
    install(['valuations'], { ...WALK_IN, contactId: 'c-9', contactLabel: 'Anna Keller' } as ValuationRead)
    renderPage()

    await openMenu(user)
    expect(screen.getByRole('menuitem', { name: new RegExp(i18n.t('valuationDetail.actions.openContact')) })).toBeTruthy()
    expect(screen.queryByRole('menuitem', attachItem())).toBeNull()
  })

  it('a used valuation lists it disabled, with the reason', async () => {
    const user = userEvent.setup()
    const backend = install(['valuations'], { ...WALK_IN, status: 'used', usedAt: '2026-11-01T08:00:00Z' } as ValuationRead)
    renderPage()

    await openMenu(user)
    const entry = await screen.findByRole('menuitem', attachItem())
    expect(entry.hasAttribute('disabled') || entry.getAttribute('data-disabled') === 'true' || entry.getAttribute('aria-disabled') === 'true').toBe(true)
    expect(entry.textContent).toContain(i18n.t('valuationDetail.actions.attachContactUsed'))
    expect(backend.callsTo(/\/valuations\/val-1\/contact$/, 'POST')).toHaveLength(0)
  })

  it('while an open contract carries it, lists it disabled with the reason (Anto, option 1)', async () => {
    const user = userEvent.setup()
    const backend = install(['valuations'], { ...WALK_IN, hasPendingContract: true } as ValuationRead)
    renderPage()

    await openMenu(user)
    const entry = await screen.findByRole('menuitem', attachItem())
    expect(entry.hasAttribute('disabled') || entry.getAttribute('data-disabled') === 'true' || entry.getAttribute('aria-disabled') === 'true').toBe(true)
    expect(entry.textContent).toContain(i18n.t('valuationDetail.actions.attachContactOpenContract'))
    expect(backend.callsTo(/\/valuations\/val-1\/contact$/, 'POST')).toHaveLength(0)
  })
})
