// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, readerSession, status, type FakeHandler, type FakeRequest, type FakeRoute } from '../../../test/fakeBackend'
import { contact } from '../../../test/fixtures'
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

/** The server's part of the trade-in: the figure sent is kept and comes off what the contact pays;
 * a save sent with another version than the deal's is refused. `extra` routes go first. */
function install(kind: Kind, start: object = {}, remove?: FakeHandler, extra: FakeRoute[] = []) {
  let deal = { ...EMPTY, ...PAGES[kind].row, ...start }
  const path = `^/sales/${kind}/d1`
  const change = (values: object) => (deal = { ...deal, ...values, version: deal.version + 1 })
  const answer = (req: FakeRequest, values: object) =>
    req.headers.get('If-Match') === String(deal.version)
      ? change(values)
      : status(409, { error: { code: 'conflict', message: 'stale', details: { currentVersion: deal.version } } })
  const backend = installFakeBackend([
    ...extra,
    { method: 'GET', match: new RegExp(`${path}$`), handler: () => deal },
    { method: 'GET', match: new RegExp(`${path}/line-items$`), handler: () => ({ items: [] }) },
    { method: 'GET', match: new RegExp(`${path}/documents$`), handler: () => ({ items: [], nextCursor: null }) },
    { method: 'GET', match: new RegExp(`${path}/terms$`), handler: () => ({ contractId: 'd1', terms: [] }) },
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
        return answer(req, {
          tradeInVin: body.vin, tradeInLabel: body.vehicleLabel, tradeInValue: value,
          payable: String(18000 - Number(value ?? 0)),
        })
      },
    },
    {
      method: 'DELETE', match: new RegExp(`${path}/trade-in$`),
      handler:
        remove ??
        ((req) =>
          answer(req, { tradeInVin: null, tradeInLabel: null, tradeInValue: null, tradeInValuationId: null, payable: '18000.00' })),
    },
  ])
  const { queryClient } = renderWithProviders(
    <Routes>
      <Route path={`/sales/${kind}/:id`} element={PAGES[kind].element} />
      <Route path="/sales" element={<p>sales list</p>} />
    </Routes>,
    { route: `/sales/${kind}/d1` },
  )
  return Object.assign(backend, {
    /** A colleague's save: the server's deal moves on, this page does not know it yet. */
    colleague: change,
    /** The page reads the deal again, as it does when the window regains the focus. */
    refetch: () => act(() => queryClient.refetchQueries({ queryKey: [kind === 'offers' ? 'sales-offer' : 'sales-contract', 'd1'] })),
  })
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

  it('«Speichern» pressed twice saves once and says nothing else', async () => {
    const backend = install(kind, CORSA)
    const user = userEvent.setup()
    await user.click(await button(text('change')))
    fireEvent.change(screen.getByLabelText(text('value')), { target: { value: '7000' } })
    await user.dblClick(screen.getByRole('button', { name: i18n.t('common.save') }))

    expect(await screen.findByText(valueLine("CHF 7'000.00"))).toBeInTheDocument()
    expect(backend.callsTo(/\/trade-in$/, 'POST')).toHaveLength(1)
    expect(screen.queryByRole('alert')).toBeNull()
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

const VIN_OF_PANDA = 'ZFA31200000123456'
const PANDA = { tradeInLabel: 'Fiat Panda', tradeInVin: VIN_OF_PANDA, tradeInValue: '3000.00', payable: '15000.00' }
const ADDRESS = {
  id: 'a1', addressType: 'domicile', addressStreet: 'Bahnhofstrasse', addressLine2: null, addressHouseNumber: '1',
  addressPostalCode: '8001', addressLocality: 'Zürich', addressCountry: 'CH', isPrimary: true,
}
/** With a buyer nothing but the trade-in stands between the page and its main action. */
const READY = { ...CORSA, contactId: 'cust-1', contactLabel: 'Hans Muster' }
const BUYER: FakeRoute[] = [
  { method: 'GET', match: /^\/contacts\/cust-1$/, handler: () => contact({ id: 'cust-1', address: ADDRESS as never }) },
]
const field = (key: string) => screen.getByLabelText<HTMLInputElement>(text(key))
const fill = (key: string, value: string) => fireEvent.change(field(key), { target: { value } })
const press = (name: string) => screen.getByRole('button', { name })
const staleText = (kind: Kind) =>
  i18n.t(kind === 'offers' ? 'offerWorkspace.errors.saveRefused.staleVersion' : 'contractDetail.errors.editRefused.staleVersion')

// Nothing is signed, generated or left over a figure that was typed and not saved (ADR-063): the
// form saves only on «Speichern», so the page has to know it is open and changed.
describe('a trade-in typed and not saved holds the page (KAN-1331, ADR-063)', () => {
  const confirm = () => press(i18n.t('contractDetail.actions.confirm'))

  it.each([
    ['saved', 'common.save'],
    ['cancelled', 'common.cancel'],
  ])('«Vertrag bestätigen» waits and says why until it is %s', async (_, way) => {
    const backend = install('contracts', READY, undefined, BUYER)
    const user = userEvent.setup()
    await user.click(await button(text('change')))
    await waitFor(() => expect(confirm()).toBeEnabled())
    fill('value', '7000')

    await waitFor(() => expect(confirm()).toBeDisabled())
    await user.hover(confirm().parentElement as HTMLElement)
    expect(await screen.findByRole('tooltip')).toHaveTextContent(text('unsaved'))

    await user.click(press(i18n.t(way)))
    await waitFor(() => expect(confirm()).toBeEnabled())
    expect(backend.callsTo(/\/trade-in$/, 'POST')).toHaveLength(way === 'common.save' ? 1 : 0)
  })

  const generate = () => press(i18n.t('offerWorkspace.continue'))
  const later = () => press(i18n.t('offerWorkspace.continueLater'))

  it.each([
    ['saved', 'common.save'],
    ['cancelled', 'common.cancel'],
  ])('«Offerte generieren» waits, says why and goes to the form until it is %s', async (_, way) => {
    const backend = install('offers', READY, undefined, BUYER)
    const user = userEvent.setup()
    await user.click(await button(text('change')))
    expect(generate()).toHaveAttribute('data-ready', 'true')
    fill('value', '7000')

    await waitFor(() => expect(generate()).toHaveAttribute('data-ready', 'false'))
    await user.click(generate())
    expect(screen.getByRole('alert')).toHaveTextContent(text('unsaved'))
    expect(field('vinLabel')).toHaveFocus()
    expect(backend.callsTo(/\/documents$/, 'POST')).toHaveLength(0)

    await user.click(press(i18n.t(way)))
    await waitFor(() => expect(generate()).toHaveAttribute('data-ready', 'true'))
  })

  it('«Später weitermachen» stays and goes to the form; cancelled, it leaves', async () => {
    install('offers', READY, undefined, BUYER)
    const user = userEvent.setup()
    await user.click(await button(text('change')))
    fill('labelLabel', 'Opel Corsa 1.2')
    await user.click(later())

    expect(field('vinLabel')).toHaveFocus()
    expect(later()).not.toHaveAttribute('data-loading')
    await user.click(press(i18n.t('common.cancel')))
    await user.click(later())
    expect(await screen.findByText('sales list')).toBeInTheDocument()
  })

  // Other parts missing come first in the bar, so the form itself says why the page stays.
  it('«Später weitermachen» says at the form why it stays, also while other parts are missing', async () => {
    install('offers', {
      containers: [
        { id: 'contact', requirement: 'required', status: 'not_started' },
        { id: 'pricing', requirement: 'required', status: 'in_progress' },
      ],
    })
    const user = userEvent.setup()
    await user.click(await button(text('add')))
    fill('vinLabel', VIN)
    expect(screen.queryByText(text('unsaved'))).toBeNull()
    await user.click(later())

    expect(field('vinLabel')).toHaveFocus()
    const card = field('vinLabel').closest<HTMLElement>('[data-offer-part="trade_in"]')!
    expect(within(card).getByRole('alert')).toHaveTextContent(text('unsaved'))
    await user.click(press(i18n.t('common.cancel')))
    await user.click(press(text('add')))
    fill('vinLabel', VIN)
    expect(screen.queryByText(text('unsaved'))).toBeNull()
    await user.click(press(i18n.t('common.cancel')))
    await user.click(later())
    expect(await screen.findByText('sales list')).toBeInTheDocument()
  })

  it.each([
    ['lands: the page leaves', undefined],
    ['is refused: the page stays with what was typed', 503],
  ])('«Später weitermachen» pressed while the form is being saved; the save %s', async (_, refusal) => {
    let release = () => {}
    const held = new Promise<void>((resolve) => { release = resolve })
    const saved = { ...EMPTY, ...PAGES.offers.row, ...READY, tradeInValue: '7000.00', version: 5 }
    install('offers', READY, undefined, [
      ...BUYER,
      {
        method: 'POST', match: /\/trade-in$/,
        handler: () => held.then(() => (refusal ? status(refusal, { error: { code: 'unavailable', message: 'x', details: null } }) : saved)),
      },
    ])
    const user = userEvent.setup()
    await user.click(await button(text('change')))
    fill('value', '7000')
    await user.click(press(i18n.t('common.save')))
    await user.click(later())
    expect(screen.queryByText('sales list')).toBeNull()
    release()

    if (refusal) {
      expect(await screen.findByText(text('saveError'))).toBeInTheDocument()
      await waitFor(() => expect(later()).not.toHaveAttribute('data-loading'))
      expect(field('value').value).toContain("7'000")
    } else {
      expect(await screen.findByText('sales list')).toBeInTheDocument()
    }
  })

  it('a form locked by a contract made meanwhile holds nobody on the page', async () => {
    const backend = install('offers', READY, undefined, BUYER)
    const user = userEvent.setup()
    await user.click(await button(text('change')))
    fill('value', '7000')
    backend.colleague({ liveContractNumber: 'C-000009', liveContractId: 'k9' })
    await backend.refetch()
    await screen.findByTestId('offer-workspace-live-contract')
    await user.click(later())
    expect(await screen.findByText('sales list')).toBeInTheDocument()
  })
})

// The form and the question are filled once, when they open; the version is read when they are
// sent. A colleague's change in between was overwritten without a word.
describe.each<Kind>(['offers', 'contracts'])('a colleague changes the trade-in meanwhile on %s (KAN-1331)', (kind) => {
  it.each([true, false])('«ändern» sends nothing over it: the form shows what now is (page read it again: %s)', async (seen) => {
    const backend = install(kind, CORSA)
    const user = userEvent.setup()
    await user.click(await button(text('change')))
    backend.colleague({ tradeInValue: '7000.00', payable: '11000.00' })
    if (seen) await backend.refetch()
    fill('labelLabel', 'Opel Corsa 1.2')
    await user.click(press(i18n.t('common.save')))

    expect(await screen.findByText(staleText(kind))).toBeInTheDocument()
    expect(field('value').value).toBe("CHF 7'000.00")
    expect(field('labelLabel').value).toBe('Opel Corsa')
    // Known here, it is not even sent; unknown, the server refuses it.
    expect(backend.callsTo(/\/trade-in$/, 'POST')).toHaveLength(seen ? 0 : 1)

    fill('labelLabel', 'Opel Corsa 1.2')
    await user.click(press(i18n.t('common.save')))
    expect(await screen.findByText('Opel Corsa 1.2')).toBeInTheDocument()
    expect(screen.queryByText(staleText(kind))).toBeNull()
    const call = backend.callsTo(/\/trade-in$/, 'POST').at(-1)!
    expect(call.headers.get('If-Match')).toBe('5')
    expect(call.body).toMatchObject({ finalOffer: '7000' })
  })

  it.each([true, false])('«entfernen» asks again about the car now on the deal (page read it again: %s)', async (seen) => {
    const backend = install(kind, CORSA)
    const user = userEvent.setup()
    await user.click(await button(text('remove')))
    const dialog = await screen.findByRole('dialog')
    backend.colleague(PANDA)
    if (seen) await backend.refetch()
    await user.click(within(dialog).getByRole('button', { name: i18n.t('common.remove') }))

    expect(await within(dialog).findByText(staleText(kind))).toBeInTheDocument()
    expect(within(dialog).getByText(text('removeQuestion', { vehicle: 'Fiat Panda' }))).toBeInTheDocument()
    expect(backend.callsTo(/\/trade-in$/, 'DELETE')).toHaveLength(seen ? 0 : 1)

    await user.click(within(dialog).getByRole('button', { name: i18n.t('common.remove') }))
    expect(await button(text('add'))).toBeInTheDocument()
    expect(backend.callsTo(/\/trade-in$/, 'DELETE').at(-1)!.headers.get('If-Match')).toBe('5')
  })

  // The server refuses the version, or the page has read the deal again: either way only a changed
  // trade-in is a reason to refuse, and what was typed is stored beside the colleague's change.
  it.each([
    ['changed', CORSA, true],
    ['changed', CORSA, false],
    ['added', {}, true],
    ['added', {}, false],
  ])('a change of anything else on the deal refuses nothing: one %s (%o, page read it again: %s)', async (_, start, seen) => {
    const backend = install(kind, start)
    const user = userEvent.setup()
    await user.click(await button(text(start === CORSA ? 'change' : 'add')))
    fill('vinLabel', VIN)
    fill('labelLabel', 'Opel Corsa 1.2')
    fill('value', '7000')
    backend.colleague({ grossPrice: '17000.00' })
    if (seen) await backend.refetch()
    await user.click(press(i18n.t('common.save')))

    expect(await screen.findByText(valueLine("CHF 7'000.00"))).toBeInTheDocument()
    expect(screen.getByText('Opel Corsa 1.2')).toBeInTheDocument()
    expect(screen.queryByText(staleText(kind))).toBeNull()
    expect(backend.callsTo(/\/trade-in$/, 'POST').map((call) => call.headers.get('If-Match'))).toEqual(seen ? ['5'] : ['4', '5'])
  })

  it('a second refusal of the version is not sent again: the form keeps what was typed', async () => {
    const backend = install(kind, CORSA, undefined, [
      {
        method: 'POST', match: /\/trade-in$/,
        handler: () => {
          const { version } = backend.colleague({ grossPrice: '17000.00' })
          return status(409, { error: { code: 'conflict', message: 'stale', details: { currentVersion: version } } })
        },
      },
    ])
    const user = userEvent.setup()
    await user.click(await button(text('change')))
    fill('value', '7000')
    await user.click(press(i18n.t('common.save')))

    expect(await screen.findByText(i18n.t('apiRefusal.staleVersion'))).toBeInTheDocument()
    expect(field('value').value).toContain("7'000")
    expect(backend.callsTo(/\/trade-in$/, 'POST')).toHaveLength(2)
  })

  it('the fields and «Abbrechen» wait while the form is being saved, so nothing typed then is lost', async () => {
    let release = () => {}
    const held = new Promise<void>((resolve) => { release = resolve })
    const saved = { ...EMPTY, ...PAGES[kind].row, ...CORSA, tradeInValue: '7000.00', version: 5 }
    install(kind, CORSA, undefined, [{ method: 'POST', match: /\/trade-in$/, handler: () => held.then(() => saved) }])
    const user = userEvent.setup()
    await user.click(await button(text('change')))
    fill('value', '7000')
    await user.click(press(i18n.t('common.save')))

    for (const key of ['vinLabel', 'labelLabel', 'value']) expect(field(key)).toBeDisabled()
    expect(press(i18n.t('common.cancel'))).toBeDisabled()
    release()
    expect(await screen.findByText(valueLine("CHF 7'000.00"))).toBeInTheDocument()
  })

  it('a car valued meanwhile is not changed here: the card shows the valuation and says why', async () => {
    const backend = install(kind, CORSA)
    const user = userEvent.setup()
    await user.click(await button(text('change')))
    backend.colleague({ tradeInValue: '7000.00', tradeInValuationId: 'v1' })
    await backend.refetch()
    fill('labelLabel', 'Opel Corsa 1.2')
    await user.click(press(i18n.t('common.save')))

    expect(await screen.findByText(staleText(kind))).toBeInTheDocument()
    expect(screen.getByText(text('fromExistingValuation'))).toBeInTheDocument()
    expect(screen.queryByLabelText(text('vinLabel'))).toBeNull()
    expect(backend.callsTo(/\/trade-in$/, 'POST')).toHaveLength(0)
  })

  it('a car taken off meanwhile is off: the question closes and nothing is sent', async () => {
    const backend = install(kind, CORSA)
    const user = userEvent.setup()
    await user.click(await button(text('remove')))
    const dialog = await screen.findByRole('dialog')
    backend.colleague({ tradeInLabel: null, tradeInVin: null, tradeInValue: null })
    await backend.refetch()
    await user.click(within(dialog).getByRole('button', { name: i18n.t('common.remove') }))

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(backend.callsTo(/\/trade-in$/, 'DELETE')).toHaveLength(0)
    expect(press(text('add'))).toBeInTheDocument()
  })
})

describe('a refused trade-in save that cannot read the deal again (KAN-1331)', () => {
  it('keeps what was typed and asks for a reload', async () => {
    let gone = false
    const backend = install('offers', CORSA, undefined, [
      {
        method: 'POST', match: /\/trade-in$/,
        handler: () => {
          gone = true
          return status(409, { error: { code: 'conflict', message: 'stale', details: { currentVersion: 5 } } })
        },
      },
    ])
    const user = userEvent.setup()
    await user.click(await button(text('change')))
    const read = globalThis.fetch
    globalThis.fetch = (input, init) =>
      gone && (init?.method ?? 'GET') === 'GET' ? Promise.reject(new TypeError('offline')) : read(input, init)
    fill('value', '7000')
    await user.click(press(i18n.t('common.save')))

    expect(await screen.findByText(i18n.t('apiRefusal.staleVersion'))).toBeInTheDocument()
    expect(field('value').value).toContain("7'000")
    expect(backend.callsTo(/\/trade-in$/, 'POST')).toHaveLength(1)
  })
})

describe('one Idempotency-Key per opening of the form (KAN-119, KAN-1331)', () => {
  it('a car saved without an answer, removed and entered again is saved again, not replayed', async () => {
    const keys: (string | null)[] = []
    const backend = install('offers', {}, undefined, [
      {
        method: 'POST', match: /\/trade-in$/,
        handler: (req) => {
          keys.push(req.headers.get('Idempotency-Key'))
          backend.colleague(CORSA)
          return status(504, { error: { code: 'unavailable', message: 'x', details: null } })
        },
      },
    ])
    const user = userEvent.setup()
    const enter = async () => {
      await user.click(await button(text('add')))
      fill('vinLabel', VIN)
      fill('labelLabel', 'Opel Corsa')
      fill('value', '6500')
      await user.click(press(i18n.t('common.save')))
      await screen.findByText(text('saveError'))
    }
    await enter()
    // A retry in the same form keeps its key.
    await user.click(press(i18n.t('common.save')))
    await waitFor(() => expect(keys).toHaveLength(2))
    await screen.findByText(text('saveError'))
    await user.click(press(i18n.t('common.cancel')))
    await backend.refetch()
    await user.click(await button(text('remove')))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: i18n.t('common.remove') }))
    await enter()

    expect(keys[0]).toBeTruthy()
    expect(keys[1]).toBe(keys[0])
    expect(keys[2]).toBeTruthy()
    expect(keys[2]).not.toBe(keys[0])
  })
})

describe('a car the server finds a valid valuation for (KAN-1331, FR-S-08)', () => {
  const valued: FakeRoute = {
    method: 'POST', match: /\/trade-in$/,
    handler: () => ({ ...EMPTY, ...PAGES.offers.row, ...CORSA, tradeInValue: '6000.00', tradeInValuationId: 'v1', version: 5 }),
  }
  const notTaken = () => text('offerNotTaken', { typed: "CHF 9'000.00", valued: "CHF 6'000.00" })

  it.each([
    ['9000', true],
    ['6000', false],
    ['', false],
  ])('typed «%s»: the card says that it was not taken: %s', async (typed, said) => {
    install('offers', {}, undefined, [valued])
    const user = userEvent.setup()
    await user.click(await button(text('add')))
    fill('vinLabel', VIN)
    fill('labelLabel', 'Opel Corsa')
    if (typed) fill('value', typed)
    await user.click(press(i18n.t('common.save')))

    expect(await screen.findByText(valueLine("CHF 6'000.00"))).toBeInTheDocument()
    expect(screen.queryAllByText(notTaken())).toHaveLength(said ? 1 : 0)
    expect(notTaken()).toContain("9'000.00")
  })

  it('the sentence goes with the car', async () => {
    install('offers', {}, () => ({ ...EMPTY, ...PAGES.offers.row, version: 6 }), [valued])
    const user = userEvent.setup()
    await user.click(await button(text('add')))
    fill('vinLabel', VIN)
    fill('labelLabel', 'Opel Corsa')
    fill('value', '9000')
    await user.click(press(i18n.t('common.save')))
    await screen.findByText(notTaken())
    await user.click(press(text('remove')))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: i18n.t('common.remove') }))

    expect(await button(text('add'))).toBeInTheDocument()
    expect(screen.queryByText(notTaken())).toBeNull()
  })
})

// The button pressed goes with the form, the card or the car; the focus fell to the top of the page.
describe('the focus follows the trade-in card (KAN-1331)', () => {
  it('«ändern» opens on the VIN; «Abbrechen» and «Speichern» return to the first button of the card', async () => {
    install('offers', CORSA)
    const user = userEvent.setup()
    await user.click(await button(text('change')))
    expect(field('vinLabel')).toHaveFocus()
    await user.click(press(i18n.t('common.cancel')))
    expect(press(text('change'))).toHaveFocus()

    await user.click(press(text('change')))
    fill('value', '7000')
    await user.click(press(i18n.t('common.save')))
    await screen.findByText(valueLine("CHF 7'000.00"))
    await waitFor(() => expect(press(text('change'))).toHaveFocus())
  })

  it('the car added by hand leaves the focus on its card', async () => {
    install('offers')
    const user = userEvent.setup()
    await user.click(await button(text('add')))
    expect(field('vinLabel')).toHaveFocus()
    fill('vinLabel', VIN)
    fill('labelLabel', 'Opel Corsa')
    await user.click(press(i18n.t('common.save')))
    await waitFor(() => expect(press(text('change'))).toHaveFocus())
  })

  it('after a removal it is on the first way to a new trade-in; a cancelled one returns to «entfernen»', async () => {
    install('offers', CORSA)
    const user = userEvent.setup()
    const dialogButton = async (key: string) => within(await screen.findByRole('dialog')).getByRole('button', { name: i18n.t(key) })
    await user.click(await button(text('remove')))
    await user.click(await dialogButton('common.cancel'))
    await waitFor(() => expect(press(text('remove'))).toHaveFocus())

    await user.click(press(text('remove')))
    await user.click(await dialogButton('common.remove'))
    await waitFor(() => expect(press(text('valueWithConfigurator'))).toHaveFocus())
  })

  it('a colleague’s change that arrives moves no focus', async () => {
    const backend = install('offers', CORSA)
    const user = userEvent.setup()
    await button(text('remove'))
    const seller = screen.getAllByRole('textbox').find((input) => !(input as HTMLInputElement).disabled)!
    await user.click(seller)
    backend.colleague({ tradeInLabel: null, tradeInVin: null, tradeInValue: null })
    await backend.refetch()
    expect(await button(text('add'))).toBeInTheDocument()
    expect(seller).toHaveFocus()
  })
})

// KAN-872 met KAN-1331 in this card: without the right to read Bewertungen none is asked for and
// none is offered to make, and a trade-in is entered by hand all the same.
describe('a seller who may not read Bewertungen (KAN-872, KAN-1331)', () => {
  it.each([
    ['may', [], 1],
    ['may not', [readerSession({ valuations: null })], 0],
  ])('who %s is offered the valuation accordingly, and the manual entry always', async (_, session, offered) => {
    install('offers', {}, undefined, session)
    expect(await button(text('add'))).toBeInTheDocument()
    await waitFor(() => expect(screen.queryAllByRole('button', { name: text('valueWithConfigurator') })).toHaveLength(offered))
  })

  it('reads no valuation when the server attaches one to the car entered', async () => {
    const backend = install('offers', {}, undefined, [
      readerSession({ valuations: null }),
      {
        method: 'POST', match: /\/trade-in$/,
        handler: () => ({ ...EMPTY, ...PAGES.offers.row, ...CORSA, tradeInValuationId: 'v1', version: 5 }),
      },
    ])
    const user = userEvent.setup()
    await user.click(await button(text('add')))
    fill('vinLabel', VIN)
    fill('labelLabel', 'Opel Corsa')
    await user.click(press(i18n.t('common.save')))

    expect(await screen.findByText('Opel Corsa')).toBeInTheDocument()
    expect(screen.getByText(text('fromExistingValuation'))).toBeInTheDocument()
    expect(backend.callsTo(/^\/valuations/)).toHaveLength(0)
  })
})
