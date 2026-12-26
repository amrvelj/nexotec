// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes, useLocation } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend, readableModulesOf, readerSession, status, type FakeRoute } from '../../../../test/fakeBackend'
import { contact } from '../../../../test/fixtures'
import type { ContactRead } from '../../../../api/types'
import { ContactDetailPage } from '../../pages/ContactDetailPage'

// KAN-963 (Parts, section 3.2): «Parts adds its own section to such a contact» — a company contact
// holding the role «supplier» (ruling 199) shows what the Betrieb's parts store keeps about him, with
// the way to T15. Not for a private person with the role, not without Aftersales, not for a user
// Parts refuses (check 152: the technician sees no section and no figure).

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const SUPPLIER = /^\/dealerships\/dealership-1\/parts\/suppliers\/c1$/

const partsData = {
  contactId: 'c1',
  name: 'Teile Muster AG',
  isSupplier: true,
  accountNumber: '104482',
  shopUrl: 'https://shop.teile-muster.example',
  orderEmail: 'bestellung@teile-muster.example',
  deliveryTimes: 'Touren 10:00 und 15:00',
  orderCutoff: 'Bis 11:00 für die Tour 14:00',
  returnDays: 30,
  oldPartsReturnDays: 14,
  version: 3,
}

function contactRoutes(overrides: Partial<ContactRead>): FakeRoute[] {
  return [
    { method: 'GET', match: /^\/contacts\/c1\/phones$/, handler: () => ({ items: [] }) },
    { method: 'GET', match: /^\/contacts\/c1\/emails$/, handler: () => ({ items: [] }) },
    { method: 'GET', match: /^\/contacts\/c1\/vehicles$/, handler: () => ({ items: [], nextCursor: null }) },
    { method: 'GET', match: /^\/contacts\/c1\/external-ids$/, handler: () => ({ items: [], nextCursor: null }) },
    { method: 'GET', match: /^\/contacts\/c1\/audit-log$/, handler: () => ({ items: [], nextCursor: null }) },
    { method: 'GET', match: /^\/sales\/offers$/, handler: () => ({ items: [], nextCursor: null }) },
    { method: 'GET', match: /^\/sales\/contracts$/, handler: () => ({ items: [], nextCursor: null }) },
    { method: 'GET', match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [] }) },
    { method: 'GET', match: /^\/contacts\/c1$/, handler: () => contact({ id: 'c1', ...overrides }) },
  ]
}

const SUPPLIER_BUSINESS: Partial<ContactRead> = {
  contactType: 'business',
  companyName: 'Teile Muster AG',
  firstName: null,
  lastName: null,
  roles: ['supplier'],
}

function session(entitlements: string[]): FakeRoute {
  return {
    method: 'GET',
    match: /\/auth\/me$/,
    handler: () => ({
      user: {
        id: 'user-1', dealershipId: 'dealership-1', firstName: 'Pia', lastName: 'Teile', email: 'pt@example.ch', phone: null, role: 'manager',
        accessRoles: ['manager'], isDealerManager: true, employmentStatus: 'active', authIdentityId: 'auth-1', status: 'active', version: 1,
        createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
      },
      activeDealership: { id: 'dealership-1', legalName: 'Garage Muster AG', status: 'active' },
      memberships: [{ id: 'dealership-1', legalName: 'Garage Muster AG' }],
      entitlements,
      readableModules: readableModulesOf(entitlements),
      writableCapabilities: [],
    }),
  }
}

function Where() {
  return <p>{`at ${useLocation().pathname}`}</p>
}

function renderDetail() {
  renderWithProviders(
    <Routes>
      <Route path="/contacts/:id" element={<ContactDetailPage />} />
      <Route path="/parts/suppliers/:contactId" element={<Where />} />
    </Routes>,
    { route: '/contacts/c1' },
  )
}

const overviewShown = () => screen.findAllByText(t('contactDetail.overview.cards.relationship'))

describe('the Parts section on a supplier contact (KAN-963, section 3.2)', () => {
  it('a company supplier shows what the parts store keeps about him, and opens T15', async () => {
    const user = userEvent.setup()
    installFakeBackend([...contactRoutes(SUPPLIER_BUSINESS), { method: 'GET', match: SUPPLIER, handler: () => partsData }])
    renderDetail()
    const link = await screen.findByRole('link', { name: t('parts.supplier.openInParts') })
    const card = link.closest('[data-card="supplier-parts"]') as HTMLElement
    expect(within(card).getByText(t('parts.supplier.partsTitle'))).toBeTruthy()
    expect(within(card).getByText('104482')).toBeTruthy()
    expect(within(card).getByText('Bis 11:00 für die Tour 14:00')).toBeTruthy()
    expect(within(card).getByText(t('parts.supplier.days', { count: 30 }))).toBeTruthy()
    expect(within(card).getByRole('link', { name: 'https://shop.teile-muster.example' }).getAttribute('target')).toBe('_blank')
    // On the contact itself the note «address and people are the contact's» is left out.
    expect(within(card).queryByText(t('parts.suppliers.note'))).toBeNull()
    await user.click(link)
    expect(await screen.findByText('at /parts/suppliers/c1')).toBeTruthy()
  })

  it('check 152: a user Parts refuses (the technician) sees no section and no error', async () => {
    const backend = installFakeBackend([
      ...contactRoutes(SUPPLIER_BUSINESS),
      { method: 'GET', match: SUPPLIER, handler: () => status(403, { error: { code: 'forbidden', message: 'no' } }) },
    ])
    renderDetail()
    await overviewShown()
    await waitFor(() => expect(backend.callsTo(SUPPLIER, 'GET')).toHaveLength(1))
    // A refusal is final: the query's own retry (which the test client's `retry: false` does not
    // override) asks nothing again past its first delay (1 s).
    await new Promise((resolve) => setTimeout(resolve, 1_500))
    expect(backend.callsTo(SUPPLIER, 'GET')).toHaveLength(1)
    expect(screen.queryByText(t('parts.supplier.partsTitle'))).toBeNull()
    expect(screen.queryByText(t('parts.supplier.sectionLoadError'))).toBeNull()
    expect(screen.queryByText(/CHF/)).toBeNull()
  })

  it('a supplier Parts does not know (404) is final too: no section, no error, asked once', async () => {
    const backend = installFakeBackend([
      ...contactRoutes(SUPPLIER_BUSINESS),
      { method: 'GET', match: SUPPLIER, handler: () => status(404, { error: { code: 'not_found', message: 'no' } }) },
    ])
    renderDetail()
    await overviewShown()
    await waitFor(() => expect(backend.callsTo(SUPPLIER, 'GET')).toHaveLength(1))
    await new Promise((resolve) => setTimeout(resolve, 1_500))
    expect(backend.callsTo(SUPPLIER, 'GET')).toHaveLength(1)
    expect(screen.queryByText(t('parts.supplier.partsTitle'))).toBeNull()
    expect(screen.queryByText(t('parts.supplier.sectionLoadError'))).toBeNull()
  })

  it('another failure is said, and «Neu laden» asks again', async () => {
    const user = userEvent.setup()
    let fail = true
    installFakeBackend([
      ...contactRoutes(SUPPLIER_BUSINESS),
      { method: 'GET', match: SUPPLIER, handler: () => (fail ? status(500, { error: { code: 'internal', message: 'boom' } }) : partsData) },
    ])
    renderDetail()
    expect(await screen.findByText(t('parts.supplier.sectionLoadError'), {}, { timeout: 15_000 })).toBeTruthy()
    fail = false
    await user.click(screen.getByRole('button', { name: t('parts.article.reload') }))
    expect(await screen.findByText('104482')).toBeTruthy()
  })

  it('a private person holding the role (he sold the garage a car) gets no section (ruling 199)', async () => {
    const backend = installFakeBackend([...contactRoutes({ contactType: 'individual', roles: ['supplier'] }), { method: 'GET', match: SUPPLIER, handler: () => partsData }])
    renderDetail()
    await overviewShown()
    expect(screen.queryByText(t('parts.supplier.openInParts'))).toBeNull()
    expect(backend.callsTo(SUPPLIER, 'GET')).toHaveLength(0)
  })

  it('a company that is only a customer gets no section', async () => {
    const backend = installFakeBackend([...contactRoutes({ ...SUPPLIER_BUSINESS, roles: ['customer'] }), { method: 'GET', match: SUPPLIER, handler: () => partsData }])
    renderDetail()
    await overviewShown()
    expect(screen.queryByText(t('parts.supplier.openInParts'))).toBeNull()
    expect(backend.callsTo(SUPPLIER, 'GET')).toHaveLength(0)
  })

  it.each([
    ['a Betrieb without Aftersales has no Parts (ADR-258)', session(ALL_ENTITLEMENTS.filter((code) => code !== 'aftersales' && code !== 'parts'))],
    ['a role that does not read Werkstatt does not read Parts (KAN-872)', readerSession({ workshop: null })],
  ])('%s, so no section and no request', async (_who, signedIn) => {
    const backend = installFakeBackend([
      ...contactRoutes(SUPPLIER_BUSINESS),
      { method: 'GET', match: SUPPLIER, handler: () => partsData },
      signedIn,
    ])
    renderDetail()
    await overviewShown()
    expect(screen.queryByText(t('parts.supplier.openInParts'))).toBeNull()
    expect(backend.callsTo(SUPPLIER, 'GET')).toHaveLength(0)
  })
})
