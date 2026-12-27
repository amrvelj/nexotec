// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_GATED_CAPABILITIES, BETRIEBS_ADMIN_SESSION, installFakeBackend, type FakeBackend, type FakeRoute } from '../../../../test/fakeBackend'
import { CompanyDataPage } from './CompanyDataPage'

// KAN-914 criterion 18 (D-A-53): a Nexotec employee with a customer's Betrieb open enters identity, VAT,
// fiscal defaults and bank accounts freely until it is activated; from then on each change needs a
// stated reason, and without one nothing is sent. The dealer is never asked.

const REASON = /^Grund der Änderung/
const MISSING = 'Geben Sie an, warum Sie das ändern.'

const dealership = (status: string) => ({
  id: 'd-9', dealerGroupId: 'g', legalName: 'Garage Neu AG', tradeName: 'Garage Neu', franchiseType: 'independent', oemAffiliations: null,
  address: { street: 'Weg', houseNumber: '1', postalCode: '3000', locality: 'Bern', canton: 'BE', country: 'CH' },
  correspondenceAddress: null, billingAddress: null, phone: '+41311112233', email: null, website: null, uid: 'CHE-123.456.788',
  vatNumber: null, vatLiable: true, status, vatRate: null, ageingAlertThresholds: null, legalForm: 'ag', commercialRegisterOffice: 'BE',
  hrNumber: null, astraOperatorNumber: null, collectiveVehicleLicences: null, associationMemberships: null, defaultCorrespondenceLanguage: 'de',
  version: 3, createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z', createdBy: null, updatedBy: null,
})
const SETTINGS = {
  dealershipId: 'd-9', currency: 'CHF', cashRounding: '0.05', defaultPaymentTermsDays: 30, fiscalYearStart: '01-01', accountingSystem: null,
  mandant: null, chartOfAccountsVariant: 'kmu', periodLockPolicy: 'month_end_close', addressAutocompleteEnabled: true, version: 1,
  createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z', updatedBy: null,
}
const ACCOUNT = {
  id: 'acc-1', dealershipId: 'd-9', accountHolder: 'Garage Neu AG', bankName: 'ZKB', iban: 'CH9300762011623852957', bic: null, qrIban: null,
  qrReferenceType: 'non', creditorReferencePrefix: null, label: 'Hauptkonto', isDefault: false, version: 1,
  createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z', createdBy: null, updatedBy: null,
}
const STAFF: FakeRoute = {
  method: 'GET',
  match: /\/auth\/me$/,
  handler: () => ({
    user: { id: 'petra', firstName: 'Petra', lastName: 'Support', email: 'p@example.ch', accessRoles: ['platform_admin'] },
    activeDealership: { id: 'nexotec', legalName: 'Nexotec AG', status: 'active' },
    memberships: [], entitlements: [], readableModules: [], writableCapabilities: ALL_GATED_CAPABILITIES, isActiveDealershipManager: false,
  }),
}

async function open(status: 'active' | 'pending_onboarding', session: FakeRoute = STAFF): Promise<{ backend: FakeBackend; user: ReturnType<typeof userEvent.setup> }> {
  sessionStorage.setItem('nexotec.commissioning', JSON.stringify({ id: 'd-9', name: 'Garage Neu', userId: 'petra' }))
  const backend = installFakeBackend([
    session,
    { method: 'GET', match: /\/dealerships\/[^/]+$/, handler: () => dealership(status) },
    { method: 'PATCH', match: /\/dealerships\/[^/]+$/, handler: (req) => ({ ...dealership(status), ...(req.body as object), version: 4 }) },
    { method: 'GET', match: /\/entitlements$/, handler: () => ({ modules: ['sales'], entitlementsVersion: 1, dealershipVersion: 1 }) },
    { method: 'GET', match: /\/settings$/, handler: () => SETTINGS },
    { method: 'PATCH', match: /\/settings$/, handler: (req) => ({ ...SETTINGS, ...(req.body as object), version: 2 }) },
    { method: 'GET', match: /\/bank-accounts$/, handler: () => ({ items: [ACCOUNT] }) },
    { method: 'POST', match: /\/bank-accounts$/, handler: () => ACCOUNT },
    { method: 'PATCH', match: /\/bank-accounts\/acc-1$/, handler: () => ({ ...ACCOUNT, version: 2 }) },
    { method: 'DELETE', match: /\/bank-accounts\/acc-1$/, handler: () => ({}) },
  ])
  renderWithProviders(<CompanyDataPage />, { route: '/administration/advanced/company-data' })
  await screen.findByRole('region', { name: 'Kaufmännische Vorgaben' })
  await screen.findByText('Hauptkonto')
  return { backend, user: userEvent.setup() }
}
const section = (name: string) => within(screen.getByRole('region', { name }))
const accountMenu = async (user: ReturnType<typeof userEvent.setup>, action: string) => {
  await user.click(section('Bankverbindungen').getByRole('button', { name: 'Zeilenaktionen' }))
  await user.click(await screen.findByRole('menuitem', { name: action }))
  return within(await screen.findByRole('dialog'))
}

beforeEach(() => sessionStorage.clear())
afterEach(() => sessionStorage.clear())

describe('a Nexotec employee in an active Betrieb states why (KAN-914)', () => {
  it('for the legal identity: refused without a reason, sent with it', async () => {
    const { backend, user } = await open('active')
    const legal = section('Rechtliche Identität')
    await user.type(legal.getByLabelText(/MWST-Nummer/), 'CHE-123.456.788 MWST')
    await user.click(legal.getByRole('checkbox', { name: /Handelsregister entsprechen/ }))
    expect(legal.queryByLabelText('Grund (optional)')).toBeNull()
    await user.click(legal.getByRole('button', { name: 'Speichern' }))
    expect(legal.getByText(MISSING)).toBeInTheDocument()
    expect(backend.callsTo(/\/dealerships\/d-9$/, 'PATCH')).toHaveLength(0)

    await user.type(legal.getByLabelText(REASON), 'Eintrag im Register')
    await user.click(legal.getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(backend.callsTo(/\/dealerships\/d-9$/, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(/\/dealerships\/d-9$/, 'PATCH')[0].body).toEqual({ vatNumber: 'CHE-123.456.788 MWST', confirmation: true, auditNote: 'Eintrag im Register' })
  })

  it('for the fiscal defaults and the VAT rate: one reason, kept with both records', async () => {
    const { backend, user } = await open('active')
    const fiscal = section('Kaufmännische Vorgaben')
    expect(fiscal.queryByLabelText(REASON)).toBeNull()
    await user.type(fiscal.getByLabelText('Mandant'), '42')
    await user.type(fiscal.getByLabelText(/MWST-Satz/), '8.1')
    await user.click(fiscal.getByRole('button', { name: 'Speichern' }))
    expect(fiscal.getByText(MISSING)).toBeInTheDocument()
    expect(backend.calls.filter((call) => call.method === 'PATCH')).toHaveLength(0)

    await user.type(fiscal.getByLabelText(REASON), 'Auftrag vom 3.12.')
    await user.click(fiscal.getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(backend.callsTo(/\/dealerships\/d-9$/, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(/\/settings$/, 'PATCH')[0].body).toEqual({ mandant: '42', reason: 'Auftrag vom 3.12.' })
    expect(backend.callsTo(/\/dealerships\/d-9$/, 'PATCH')[0].body).toEqual({ vatRate: '8.1', auditNote: 'Auftrag vom 3.12.' })
  })

  it('for a bank account: to change it, to make it the invoice account and to delete it', async () => {
    const { backend, user } = await open('active')
    const writes = () => backend.calls.filter((call) => call.method !== 'GET' && /bank-accounts/.test(call.pathname))

    const edit = await accountMenu(user, 'Bearbeiten')
    await user.clear(edit.getByLabelText(/^Bezeichnung/))
    await user.type(edit.getByLabelText(/^Bezeichnung/), 'Werkstatt')
    await user.click(edit.getByRole('button', { name: 'Speichern' }))
    expect(edit.getByText(MISSING)).toBeInTheDocument()
    expect(writes()).toHaveLength(0)
    await user.type(edit.getByLabelText(REASON), 'Neues Konto')
    await user.click(edit.getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(writes()).toHaveLength(1))
    expect(writes()[0].body).toEqual({ label: 'Werkstatt', reason: 'Neues Konto' })
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())

    const standard = await accountMenu(user, 'Als Rechnungskonto festlegen')
    expect(standard.getByLabelText(REASON)).toHaveValue('')
    await user.type(standard.getByLabelText(REASON), 'Bank gewechselt')
    await user.click(standard.getByRole('button', { name: 'Als Rechnungskonto festlegen' }))
    await waitFor(() => expect(writes()).toHaveLength(2))
    expect(writes()[1].body).toEqual({ isDefault: true, reason: 'Bank gewechselt' })
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())

    const remove = await accountMenu(user, 'Konto entfernen')
    await user.click(remove.getByRole('button', { name: 'Konto entfernen' }))
    expect(remove.getByText(MISSING)).toBeInTheDocument()
    await user.type(remove.getByLabelText(REASON), 'Konto & Vertrag beendet')
    await user.click(remove.getByRole('button', { name: 'Konto entfernen' }))
    await waitFor(() => expect(writes()).toHaveLength(3))
    expect(writes()[2].method).toBe('DELETE')
    expect(writes()[2].params.get('reason')).toBe('Konto & Vertrag beendet')
  })
})

describe('no reason is asked', () => {
  it.each([
    ['of Nexotec before the Betrieb is activated', 'pending_onboarding' as const, STAFF],
    ['of the Betriebs-Admin', 'active' as const, BETRIEBS_ADMIN_SESSION],
  ])('%s', async (_who, status, session) => {
    const { backend, user } = await open(status, session)
    const fiscal = section('Kaufmännische Vorgaben')
    await user.type(fiscal.getByLabelText('Mandant'), '42')
    expect(fiscal.queryByLabelText(REASON)).toBeNull()
    await user.click(fiscal.getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(backend.callsTo(/\/settings$/, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(/\/settings$/, 'PATCH')[0].body).toEqual({ mandant: '42' })

    await user.click(section('Bankverbindungen').getByRole('button', { name: 'Zeilenaktionen' }))
    await user.click(await screen.findByRole('menuitem', { name: 'Als Rechnungskonto festlegen' }))
    await waitFor(() => expect(backend.callsTo(/\/bank-accounts\/acc-1$/, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(/\/bank-accounts\/acc-1$/, 'PATCH')[0].body).toEqual({ isDefault: true })
  })
})
