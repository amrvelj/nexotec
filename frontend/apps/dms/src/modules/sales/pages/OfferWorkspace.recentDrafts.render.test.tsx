// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes, useLocation } from 'react-router-dom'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status } from '../../../test/fakeBackend'
import type { RecentDraftList, SalesOfferRead } from '../../../api/types'
import { OfferDetailPage } from './OfferDetailPage'

// KAN-1695 (Anto, 27.12.2026, option A) — «Zuletzt begonnen» above an empty new offer: the user's own
// drafts, one press continues one. Gone as soon as something is entered in the new offer.

const container = (id: string, requirement: string, state = 'not_started') => ({ id, requirement, status: state })
const EMPTY = {
  id: 'new', offerNumber: null, status: 'draft', contactId: null, contactLabel: null, vehicleSource: null,
  stockItemId: null, vehicleLabel: null, tradeInVehicleId: null, tradeInConfigurationId: null, tradeInLabel: null,
  tradeInVin: null, tradeInValuationId: null, tradeInValue: null, version: 1,
  leasingDownPayment: null, leasingTermMonths: null, leasingKmPerYear: null,
  liveContractId: null, liveContractNumber: null, ownerUserId: null, ownerLabel: null,
  // As the server sends them for a new offer: «Leasing» is never «not_started» (priced_deal.py).
  containers: [
    container('contact', 'required'), container('vehicle', 'required'), container('pricing', 'required'), container('trade_in', 'optional'),
    container('leasing', 'optional', 'placeholder'),
  ],
} as unknown as SalesOfferRead
const STARTED = { ...EMPTY, id: 'laura', contactLabel: 'Laura Muster', vehicleSource: 'manual', vehicleLabel: 'Škoda Enyaq 85', version: 6 } as SalesOfferRead

// 27.12.2026, 15:00 where the user sits.
const NOW = new Date(2026, 11, 27, 15, 0)
const at = (day: number, hour: number, minute: number) => new Date(2026, 11, day, hour, minute).toISOString()
const DRAFTS: RecentDraftList['items'] = [
  { id: 'laura', contactLabel: 'Laura Muster', vehicleLabel: 'Škoda Enyaq 85', changedAt: at(27, 14, 10) },
  { id: 'garage', contactLabel: 'Garage Beispiel AG', vehicleLabel: 'VW ID. Buzz Cargo', changedAt: at(26, 17, 32) },
  { id: 'reto', contactLabel: 'Reto Beispiel', vehicleLabel: null, changedAt: at(22, 9, 0) },
  { id: 'cupra', contactLabel: null, vehicleLabel: 'Cupra Born 170 kW', changedAt: at(19, 9, 0) },
]

function Where() {
  return <div data-testid="where">{useLocation().pathname}</div>
}

function open(offer: Partial<SalesOfferRead> = {}, answer: () => unknown = () => ({ items: DRAFTS })) {
  let current = { ...EMPTY, ...offer } as SalesOfferRead
  const backend = installFakeBackend([
    { method: 'GET', match: /^\/sales\/offers\/recent-drafts$/, handler: answer },
    { method: 'GET', match: /^\/sales\/offers\/new$/, handler: () => current },
    { method: 'GET', match: /^\/sales\/offers\/laura$/, handler: () => STARTED },
    {
      method: 'PATCH',
      match: /^\/sales\/offers\/new$/,
      handler: ({ body }) => (current = { ...current, ...(body as object), version: current.version + 1 } as SalesOfferRead),
    },
    { method: 'GET', match: /\/line-items$/, handler: () => ({ items: [] }) },
    { method: 'GET', match: /^\/integrations\/capabilities\//, handler: () => ({ capabilityCode: 'x', granted: false }) },
  ])
  renderWithProviders(
    <>
      <Where />
      <Routes>
        <Route path="/sales/offers/:id" element={<OfferDetailPage />} />
      </Routes>
    </>,
    { route: '/sales/offers/new' },
  )
  return backend
}

const list = () => screen.findByRole('list', { name: i18n.t('offerWorkspace.recentDrafts.title') })
const noList = () => expect(screen.queryByRole('list', { name: i18n.t('offerWorkspace.recentDrafts.title') })).toBeNull()

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'], now: NOW })
})
afterEach(async () => {
  vi.useRealTimers()
  await i18n.changeLanguage('de')
})

describe('«Zuletzt begonnen» (KAN-1695)', () => {
  it('names each draft’s contact, car and last change, and says what is missing', async () => {
    const backend = open()
    const rows = within(await list()).getAllByRole('listitem')

    expect(rows.map((row) => row.textContent)).toEqual([
      'Laura MusterŠkoda Enyaq 85geändert heute, 14:10Weiterfahren',
      'Garage Beispiel AGVW ID. Buzz Cargogeändert gestern, 17:32Weiterfahren',
      'Reto BeispielOhne Fahrzeuggeändert am 22.12.2026Weiterfahren',
      'Ohne KontaktCupra Born 170 kWgeändert am 19.12.2026Weiterfahren',
    ])
    expect(screen.getByText('Zuletzt begonnen')).toBeInTheDocument()
    expect(
      screen.getByText('Ihre Entwürfe der letzten 30 Tage. Ohne Änderung wird ein Entwurf nach 30 Tagen gelöscht.'),
    ).toBeInTheDocument()
    expect(backend.callsTo(/recent-drafts$/)[0].params.get('exceptOfferId')).toBe('new')
  })

  it.each([
    ['fr', 'Commencés récemment', 'Laura MusterŠkoda Enyaq 85modifié aujourd’hui, 14:10Continuer', 'Sans contact'],
    ['it', 'Iniziate di recente', 'Laura MusterŠkoda Enyaq 85modificata oggi, 14:10Continua', 'Senza contatto'],
    ['en', 'Recently started', 'Laura MusterŠkoda Enyaq 85changed today, 14:10Continue', 'No contact'],
  ])('%s', async (language, title, first, withoutContact) => {
    await i18n.changeLanguage(language)
    open()
    const rows = within(await screen.findByRole('list', { name: title })).getAllByRole('listitem')
    expect(rows[0]).toHaveTextContent(first)
    expect(rows[3]).toHaveTextContent(withoutContact)
  })

  it('«Weiterfahren» opens that draft, which suggests none itself', async () => {
    open()
    await userEvent.click(within(await list()).getByRole('link', { name: 'Weiterfahren: Laura Muster, Škoda Enyaq 85' }))

    expect(screen.getByTestId('where')).toHaveTextContent('/sales/offers/laura')
    expect((await screen.findAllByText('Škoda Enyaq 85')).length).toBeGreaterThan(0)
    noList()
  })

  it('goes as soon as something is typed, before it is saved, and does not come back', async () => {
    const backend = open()
    await list()
    const months = screen.getByLabelText(i18n.t('offerWorkspace.leasing.termMonths'))
    fireEvent.change(months, { target: { value: '48' } })
    await waitFor(noList)
    expect(backend.callsTo(/^\/sales\/offers\/new$/, 'PATCH')).toHaveLength(0)

    fireEvent.change(months, { target: { value: '' } })
    await new Promise((resolve) => setTimeout(resolve, 700))
    noList()
  })

  it.each<[string, Partial<SalesOfferRead>]>([
    ['was changed before', { version: 2 }],
    ['has a contact, as one started on the contact', { containers: [container('contact', 'required', 'complete')] } as Partial<SalesOfferRead>],
    ['has a contract', { liveContractId: 'c1', liveContractNumber: 'C-000001' }],
  ])('an offer that %s suggests none', async (_, offer) => {
    const backend = open(offer)
    await screen.findByText(i18n.t('offerWorkspace.title'))
    await screen.findByText(i18n.t('offerContainers.leasing'))
    noList()
    expect(backend.callsTo(/recent-drafts$/)).toHaveLength(0)
  })

  it.each<[string, () => unknown]>([
    ['no draft', () => ({ items: [] })],
    ['a list that cannot be read', () => status(500, { code: 'internal', message: 'x' })],
  ])('%s: no card, and the new offer is there', async (_, answer) => {
    const backend = open({}, answer)
    await screen.findByText(i18n.t('offerContainers.leasing'))
    await waitFor(() => expect(backend.callsTo(/recent-drafts$/).length).toBeGreaterThan(0))
    noList()
    expect(screen.queryByText(i18n.t('offerWorkspace.recentDrafts.title'))).toBeNull()
    expect(screen.queryByRole('alert')).toBeNull()
  })
})
