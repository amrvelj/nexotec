// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status, type FakeHandler } from '../../../test/fakeBackend'
import type { TradeInRequest } from '../../../api/types'
import { ContractDetailPage } from './ContractDetailPage'
import { OfferWorkspacePage } from './OfferWorkspacePage'

// KAN-1331 — a trade-in entered by hand showed its name alone and could not be changed or taken
// off, and the contract said «Eintausch —». It now keeps the seller's final offer; the card shows
// name, VIN and value, opens the same form again («ändern») and takes the car off, asked first
// («entfernen»). One card on the offer and on a pending contract, so both run here.

const VIN = 'WVWZZZ1KZAW133100'
const text = (key: string, options?: Record<string, unknown>) => i18n.t(`offerWorkspace.tradeIn.${key}`, options)

const PAGES = {
  offers: { element: <OfferWorkspacePage />, row: { offerNumber: 'ANG-2026-0001', status: 'draft' } },
  contracts: { element: <ContractDetailPage />, row: { contractNumber: 'C-000007', status: 'pending', financing: 'cash' } },
}
type Kind = keyof typeof PAGES

const EMPTY = {
  id: 'd1', contactId: null, contactLabel: null, vehicleSource: 'manual', vehicleLabel: 'Volkswagen Käfer', stockItemId: null,
  vehicleSnapshotFrozenAt: '2026-12-01T08:00:00Z',
  grossPrice: '18000.00', payable: '18000.00', tradeInVehicleId: null, tradeInConfigurationId: null, tradeInLabel: null,
  tradeInVin: null, tradeInValuationId: null, tradeInValue: null, containers: [], version: 4,
}
const CORSA = { tradeInLabel: 'Opel Corsa', tradeInVin: VIN, tradeInValue: '6500.00', payable: '11500.00' }

/** The server's part of the trade-in: the figure sent is kept and comes off what the contact pays. */
function install(kind: Kind, start: object = {}, remove?: FakeHandler) {
  let deal = { ...EMPTY, ...PAGES[kind].row, ...start }
  const path = `^/sales/${kind}/d1`
  const answer = (change: object) => (deal = { ...deal, ...change, version: deal.version + 1 })
  const backend = installFakeBackend([
    { method: 'GET', match: new RegExp(`${path}$`), handler: () => deal },
    { method: 'GET', match: new RegExp(`${path}/line-items$`), handler: () => ({ items: [] }) },
    { method: 'GET', match: new RegExp(`${path}/documents$`), handler: () => ({ items: [], nextCursor: null }) },
    { method: 'GET', match: /^\/integrations\/capabilities\//, handler: () => ({ capabilityCode: 'x', granted: false }) },
    {
      method: 'GET', match: /^\/valuations\/v1$/,
      handler: () => ({ id: 'v1', source: 'manual', contactId: null, contactLabel: null, version: 1 }),
    },
    {
      method: 'POST', match: new RegExp(`${path}/trade-in$`),
      handler: (req) => {
        const body = req.body as TradeInRequest
        const value = body.finalOffer ?? null
        return answer({
          tradeInVin: body.vin, tradeInLabel: body.vehicleLabel, tradeInValue: value,
          payable: String(18000 - Number(value ?? 0)),
        })
      },
    },
    {
      method: 'DELETE', match: new RegExp(`${path}/trade-in$`),
      handler:
        remove ??
        (() =>
          answer({ tradeInVin: null, tradeInLabel: null, tradeInValue: null, tradeInValuationId: null, payable: '18000.00' })),
    },
  ])
  renderWithProviders(
    <Routes>
      <Route path={`/sales/${kind}/:id`} element={PAGES[kind].element} />
    </Routes>,
    { route: `/sales/${kind}/d1` },
  )
  return backend
}

const button = (name: string) => screen.findByRole('button', { name })
const valueLine = (amount: string) => `${text('value')}: ${amount}`

afterEach(async () => {
  cleanup()
  await i18n.changeLanguage('de')
})

describe.each<Kind>(['offers', 'contracts'])('a trade-in entered by hand on %s (KAN-1331)', (kind) => {
  it('keeps the final offer and shows name, VIN and value; what the contact pays drops by it', async () => {
    const backend = install(kind)
    const user = userEvent.setup()
    await user.click(await button(text('add')))
    await user.type(screen.getByLabelText(text('vinLabel')), VIN)
    await user.type(screen.getByLabelText(text('labelLabel')), 'Opel Corsa')
    await user.type(screen.getByLabelText(text('value')), '6500')
    await user.click(screen.getByRole('button', { name: i18n.t('common.save') }))

    expect(await screen.findByText('Opel Corsa')).toBeInTheDocument()
    expect(screen.getByText(`${text('vinLabel')}: ${VIN}`)).toBeInTheDocument()
    expect(screen.getByText(valueLine("CHF 6'500.00"))).toBeInTheDocument()
    // The contract's tiles read the same figure; the offer page has none (its document prints it).
    if (kind === 'contracts') {
      expect(screen.getByText("− CHF 6'500.00")).toBeInTheDocument()
      expect(screen.getByText("CHF 11'500.00")).toBeInTheDocument()
    }
    const [call] = backend.callsTo(/\/trade-in$/, 'POST')
    // A decimal string, never a JSON number (KAN-827).
    expect(call.body).toEqual({ vin: VIN, plate: null, canton: null, vehicleLabel: 'Opel Corsa', finalOffer: '6500' })
  })

  it('«ändern» opens the same form filled in and saves what was changed', async () => {
    const backend = install(kind, CORSA)
    const user = userEvent.setup()
    await user.click(await button(text('change')))

    expect(screen.getByLabelText<HTMLInputElement>(text('vinLabel')).value).toBe(VIN)
    expect(screen.getByLabelText<HTMLInputElement>(text('labelLabel')).value).toBe('Opel Corsa')
    const offer = screen.getByLabelText<HTMLInputElement>(text('value'))
    expect(offer.value).toBe("CHF 6'500.00")
    await user.clear(offer)
    await user.type(offer, '7000')
    await user.click(screen.getByRole('button', { name: i18n.t('common.save') }))

    expect(await screen.findByText(valueLine("CHF 7'000.00"))).toBeInTheDocument()
    const [call] = backend.callsTo(/\/trade-in$/, 'POST')
    expect(call.body).toMatchObject({ vin: VIN, finalOffer: '7000' })
    expect(call.headers.get('If-Match')).toBe('4')
  })

  it('«ändern» cancelled leaves the card as it was', async () => {
    const backend = install(kind, CORSA)
    const user = userEvent.setup()
    await user.click(await button(text('change')))
    await user.type(screen.getByLabelText(text('labelLabel')), ' 1.2')
    await user.click(screen.getByRole('button', { name: i18n.t('common.cancel') }))

    expect(screen.getByText('Opel Corsa')).toBeInTheDocument()
    expect(backend.callsTo(/\/trade-in$/, 'POST')).toHaveLength(0)
  })

  it('«entfernen» asks first; confirmed, the car is off and the contact pays the full price', async () => {
    const backend = install(kind, CORSA)
    const user = userEvent.setup()
    await user.click(await button(text('remove')))

    let dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(text('removeQuestion', { vehicle: 'Opel Corsa' }))).toBeInTheDocument()
    expect(within(dialog).queryByText(text('removeKeepsValuation'))).toBeNull()
    await user.click(within(dialog).getByRole('button', { name: i18n.t('common.cancel') }))
    expect(backend.callsTo(/\/trade-in$/, 'DELETE')).toHaveLength(0)
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())

    await user.click(await button(text('remove')))
    dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: i18n.t('common.remove') }))

    expect(await button(text('add'))).toBeInTheDocument()
    expect(screen.queryByText(`${text('vinLabel')}: ${VIN}`)).toBeNull()
    const [call] = backend.callsTo(/\/trade-in$/, 'DELETE')
    expect(call.headers.get('If-Match')).toBe('4')
  })

  it('a refused removal says why in the dialog and keeps the car', async () => {
    install(kind, CORSA, () => status(503, { error: { code: 'unavailable', message: 'Service unavailable', details: null } }))
    const user = userEvent.setup()
    await user.click(await button(text('remove')))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: i18n.t('common.remove') }))

    expect(await within(dialog).findByText(text('removeError'))).toBeInTheDocument()
    expect(screen.getByText('Opel Corsa')).toBeInTheDocument()
  })

  it('a valued trade-in is not changed here, only removed; its valuation is kept', async () => {
    install(kind, { ...CORSA, tradeInValuationId: 'v1' })
    const user = userEvent.setup()
    await user.click(await button(text('remove')))

    expect(within(await screen.findByRole('dialog')).getByText(text('removeKeepsValuation'))).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: text('change') })).toBeNull()
  })

  it('one saved before it kept a figure says that none is given', async () => {
    install(kind, { ...CORSA, tradeInValue: null, payable: '18000.00' })
    expect(await screen.findByText(valueLine(i18n.t('common.notSet')))).toBeInTheDocument()
  })
})

describe('the final offer of a trade-in entered by hand (KAN-1331)', () => {
  it('a negative figure is refused at the field and nothing is sent', async () => {
    const backend = install('offers', CORSA)
    const user = userEvent.setup()
    await user.click(await button(text('change')))
    const offer = screen.getByLabelText(text('value'))
    await user.clear(offer)
    await user.type(offer, '-5')
    await user.click(screen.getByRole('button', { name: i18n.t('common.save') }))

    expect(await screen.findByText(i18n.t('common.notNegative'))).toBeInTheDocument()
    expect(backend.callsTo(/\/trade-in$/, 'POST')).toHaveLength(0)
  })

  it.each(['de', 'fr', 'it', 'en'])('the card and its question are in the language of the user (%s)', async (language) => {
    await i18n.changeLanguage(language)
    install('offers', CORSA)
    const user = userEvent.setup()
    await user.click(await button(i18n.getResource(language, 'translation', 'offerWorkspace.tradeIn.remove') as string))
    expect(await screen.findByRole('dialog')).toHaveTextContent('Opel Corsa')
    expect(text('removeQuestion')).not.toBe('offerWorkspace.tradeIn.removeQuestion')
  })
})
