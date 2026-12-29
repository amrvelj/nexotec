// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_GATED_CAPABILITIES, BETRIEBS_ADMIN_SESSION, installFakeBackend, status, type FakeRequest, type FakeRoute } from '../../../test/fakeBackend'
import type {
  SalesContractRead,
  SalesContractRegistrationPointRead,
  SalesContractRegistrationPointUpdate,
  SalesContractRegistrationRead,
} from '../../../api/types'
import { ContractDetailPage } from './ContractDetailPage'

// KAN-1379 (HO-05; H-8, FR-S-16, FR-S-32): the plate is typed at «Kontrollschilder», on the block «Einlösung»;
// «Rechnung anfordern» shows it, or asks while the list has none; a cancelled sale lists what is done.

const SIGNED = {
  id: 'k1', contractNumber: 'C-000001', offerNumber: 'O-000001', status: 'confirmed', version: 4,
  contactId: 'cust-1', contactLabel: 'Ursula Vogt', vehicleSource: 'stock', vehicleLabel: 'Seat Leon',
  grossPrice: '32000.00', tradeInValue: null, payable: null, margin: null, financing: null,
  isInvoiceable: true, isLegacy: false, signedAt: '2026-12-01T09:00:00Z',
} as unknown as SalesContractRead

type Code = SalesContractRegistrationPointRead['code']
const point = (code: Code, over: Partial<SalesContractRegistrationPointRead> = {}): SalesContractRegistrationPointRead => ({
  code, state: 'open', optional: false, date: null, insurer: null, plateKind: null, previousDocumentReceived: false,
  plate: null, canton: null, expired: false, closedAt: null, closedByLabel: null, version: 0, ...over,
})
const registration = (plates: Partial<SalesContractRegistrationPointRead> = {}, over: Partial<SalesContractRegistrationRead> = {}) =>
  ({
    contractId: 'k1', mode: 'garage', keeperContactId: null, keeperLabel: null, remark: null, vehicleKnown: true,
    paper: 'cancelled_registration', open: true, version: 0, updatedAt: null, assignedPlate: null,
    points: [point('insurance'), point('papers_in'), point('plates', plates), point('new_registration_doc')], ...over,
  }) as SalesContractRegistrationRead

const HOLDER = {
  plateId: 'p-old', vehicleId: 'v-old', vehicleNumber: 'F-000002', vin: 'ZAR94000007123456', validFrom: '2024-03-01', version: 2,
}
const onAnotherCar = () =>
  status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'plate_current_on_other_vehicle', holders: [HOLDER] } } })
const NAMED = { plate: 'ZH 137901', vehicle: 'F-000002', vin: 'ZAR94000007123456', since: '01.03.2024' }

const POINT = /^\/sales\/contracts\/k1\/registration\/points\/(\w+)$/
const INVOICE = /^\/sales\/contracts\/k1\/request-invoice$/
const tr = (key: string, params?: Record<string, unknown>) => i18n.t(`contractDetail.registration.${key}`, params ?? {})
const inv = (key: string, params?: Record<string, unknown>) => i18n.t(`contractDetail.requestInvoice.${key}`, params ?? {})

interface Options {
  contract?: SalesContractRead
  start?: SalesContractRegistrationRead
  onPoint?: (req: FakeRequest) => unknown
  onInvoice?: (req: FakeRequest) => unknown
  routes?: FakeRoute[]
}

/** The server keeps a point as it is sent, the plate in the register's spelling. */
function backend({ contract = SIGNED, start = registration(), onPoint, onInvoice, routes = [] }: Options = {}) {
  let current = start
  const fake = installFakeBackend([
    ...routes,
    { match: /^\/sales\/contracts\/k1$/, handler: () => contract },
    { match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [] }) },
    { match: /^\/sales\/contracts\/k1\/handover$/, handler: () => ({ contractId: 'k1', deliveryDate: null, deliveryTime: null, deliveryTentative: false, version: 0 }) },
    { method: 'GET', match: /^\/sales\/contracts\/k1\/registration$/, handler: () => current },
    {
      method: 'PUT',
      match: POINT,
      handler: (req) => {
        const refused = onPoint?.(req)
        if (refused) return refused
        const code = POINT.exec(req.pathname)![1] as Code
        const { moveFrom: _answer, ...body } = req.body as SalesContractRegistrationPointUpdate
        const points = current.points.map((before) => {
          if (before.code !== code) return before
          const plate = 'plate' in body ? (body.plate ? `${body.canton} ${body.plate}` : null) : before.plate
          return { ...before, ...body, plate, version: (before.version ?? 0) + 1 } as SalesContractRegistrationPointRead
        })
        const plate = points.find((p) => p.code === 'plates')?.plate
        const day = points.find((p) => p.code === 'new_registration_doc')
        current = { ...current, points, assignedPlate: plate && day?.date ? { plate, canton: plate.slice(0, 2), validFrom: day.date } : null }
        return current
      },
    },
    { method: 'POST', match: INVOICE, handler: (req) => onInvoice?.(req) ?? contract },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/sales/contracts/:id" element={<ContractDetailPage />} />
    </Routes>,
    { route: '/sales/contracts/k1' },
  )
  return fake
}

const row = async (code: Code) => within(await screen.findByTestId(`registration-point-${code}`))
const canton = (scope: ReturnType<typeof within>) => scope.getByRole('textbox', { name: i18n.t('vehicleDetail.plates.canton') })
// Its label carries the hint's icon.
const NUMBER = { name: new RegExp(`^${i18n.t('vehicleDetail.plates.number')}`) }
const number = (scope: ReturnType<typeof within>) => scope.getByRole('textbox', NUMBER)
const save = (scope: ReturnType<typeof within>) => scope.getByRole('button', { name: tr('saveFor', { point: tr('point.plates') }) })
const sent = (fake: ReturnType<typeof backend>) => fake.callsTo(POINT, 'PUT').map((call) => [call.pathname.split('/').pop(), call.body])
type User = ReturnType<typeof userEvent.setup>

async function type(user: User, scope: ReturnType<typeof within>, plate = '137901', inCanton = 'ZH') {
  await user.click(canton(scope))
  await user.click(await screen.findByRole('option', { name: inCanton }))
  await user.clear(number(scope))
  await user.type(number(scope), plate)
}

afterEach(() => cleanup())

describe('ContractDetailPage — the plate at «Kontrollschilder» (KAN-1379)', () => {
  it('is typed with its canton, saved with the point, and says what it waits for', async () => {
    const user = userEvent.setup()
    const fake = backend()
    const plates = await row('plates')

    await user.click(save(plates))
    expect(await plates.findByText(i18n.t('common.noChanges'))).toBeInTheDocument()
    await user.type(number(plates), '137901')
    await user.click(save(plates))
    expect(await plates.findByText(inv('missing.canton'))).toBeInTheDocument()
    expect(sent(fake)).toEqual([])

    await type(user, plates)
    await user.click(save(plates))
    expect(await plates.findByText(tr('plateWaits'))).toBeInTheDocument()
    expect(sent(fake)).toEqual([
      ['plates', { state: 'open', plateKind: null, previousDocumentReceived: false, plate: '137901', canton: 'ZH' }],
    ])
  })

  it('goes with a tick pressed before it was saved, and falls away with «Keine»', async () => {
    const user = userEvent.setup()
    const fake = backend()
    const plates = await row('plates')
    await type(user, plates)
    await user.click(plates.getByRole('checkbox', { name: tr('point.plates') }))
    await waitFor(() => expect(sent(fake)).toHaveLength(1))
    expect(sent(fake)[0]![1]).toMatchObject({ state: 'done', plate: '137901', canton: 'ZH' })

    await user.click(plates.getByRole('radio', { name: tr('plate.none') }))
    await waitFor(() => expect(sent(fake)).toHaveLength(2))
    expect(sent(fake)[1]![1]).toMatchObject({ plateKind: 'none', plate: null, canton: null })
    await waitFor(() => expect(plates.queryByRole('textbox', NUMBER)).toBeNull())
  })

  it('is cleared by an empty number', async () => {
    const user = userEvent.setup()
    const fake = backend({ start: registration({ plate: 'ZH 137901', canton: 'ZH', version: 1 }) })
    const plates = await row('plates')
    expect(number(plates)).toHaveValue('137901')
    await user.clear(number(plates))
    await user.click(save(plates))
    await waitFor(() => expect(sent(fake)).toHaveLength(1))
    expect(sent(fake)[0]![1]).toMatchObject({ plate: null, canton: null })
    await waitFor(() => expect(canton(plates)).toHaveValue(''))
  })

  it('says since when the car carries it, also to a reader', async () => {
    const reader: FakeRoute = {
      ...BETRIEBS_ADMIN_SESSION,
      handler: (req) => ({
        ...(BETRIEBS_ADMIN_SESSION.handler(req) as object),
        writableCapabilities: ALL_GATED_CAPABILITIES.filter((capability) => capability !== 'sales_contracts'),
        isActiveDealershipManager: false,
      }),
    }
    backend({
      routes: [reader],
      start: registration(
        { plate: 'ZH 137901', canton: 'ZH', plateKind: 'new', state: 'done' },
        { assignedPlate: { plate: 'ZH 137901', canton: 'ZH', validFrom: '2026-12-20' } },
      ),
    })
    const plates = await row('plates')
    expect(plates.getByText(`ZH 137901 · ${tr('plateFrom', { date: '20.12.2026' })} · ${tr('plate.new')}`)).toBeInTheDocument()
    expect(plates.queryByRole('textbox')).toBeNull()
  })

  it('on another car it is asked about, and the answer names that assignment at its version', async () => {
    const user = userEvent.setup()
    const fake = backend({ onPoint: (req) => ((req.body as SalesContractRegistrationPointUpdate).moveFrom?.length ? undefined : onAnotherCar()) })
    const plates = await row('plates')
    await type(user, plates)
    await user.click(save(plates))

    expect(await plates.findByText(i18n.t('vehicleDetail.plates.onOtherVehicle', NAMED))).toBeInTheDocument()
    expect(plates.getByText(i18n.t('contractDetail.plate.moveIsFinal'))).toBeInTheDocument()
    // The question is all there is: no text says that the save failed.
    expect(plates.getAllByRole('alert')).toHaveLength(1)
    await user.click(plates.getByRole('button', { name: tr('plateMove') }))
    expect(await plates.findByText(tr('plateWaits'))).toBeInTheDocument()
    expect(sent(fake)[1]![1]).toMatchObject({ plate: '137901', canton: 'ZH', moveFrom: [{ plateId: 'p-old', version: 2 }] })
    expect(plates.queryByText(i18n.t('vehicleDetail.plates.moveQuestion'))).toBeNull()
  })

  it('is asked about at «Eingelöst am» too, and «Abbrechen» leaves the tick off', async () => {
    const user = userEvent.setup()
    const fake = backend({
      start: registration({ plate: 'ZH 137901', canton: 'ZH', version: 1 }),
      onPoint: (req) => ((req.body as SalesContractRegistrationPointUpdate).moveFrom?.length ? undefined : onAnotherCar()),
    })
    const registered = await row('new_registration_doc')
    const tick = registered.getByRole('checkbox', { name: tr('point.new_registration_doc') })
    await user.click(tick)
    expect(await registered.findByText(i18n.t('vehicleDetail.plates.onOtherVehicle', NAMED))).toBeInTheDocument()
    await user.click(registered.getByRole('button', { name: i18n.t('common.cancel') }))
    expect(registered.queryByText(i18n.t('vehicleDetail.plates.moveQuestion'))).toBeNull()
    expect(tick).not.toBeChecked()

    await user.click(tick)
    await user.click(await registered.findByRole('button', { name: tr('plateMove') }))
    await waitFor(() => expect(tick).toBeChecked())
    expect(sent(fake).at(-1)![1]).toMatchObject({ state: 'done', moveFrom: [{ plateId: 'p-old', version: 2 }] })
  })

  it('refused for the other car’s day, it says where to clarify it, not to pick another day', async () => {
    const user = userEvent.setup()
    backend({ onPoint: () => status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'plate_move_before_start' } } }) })
    const plates = await row('plates')
    await type(user, plates)
    await user.click(save(plates))
    expect(await plates.findByText(i18n.t('contractDetail.plate.moveBeforeStart'))).toBeInTheDocument()
  })

  it('on another car, a change of who registers says at which one to end it', async () => {
    const user = userEvent.setup()
    backend({ routes: [{ method: 'PATCH', match: /^\/sales\/contracts\/k1\/registration$/, handler: () => onAnotherCar() }] })
    await row('plates')

    await user.click(screen.getByRole('radio', { name: tr('mode.buyer') }))

    expect(await screen.findByText(i18n.t('contractDetail.plate.endThere', { vehicle: HOLDER.vehicleNumber }))).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: tr('mode.garage') })).toBeChecked()
  })

  it('of a buyer who registers the car himself waits for the invoice', async () => {
    backend({
      start: registration({}, {
        mode: 'buyer', points: [point('buyer_papers_given'), point('plates', { optional: true, plate: 'ZH 1', canton: 'ZH' })],
      }),
    })
    expect(await (await row('plates')).findByText(tr('plateWaitsForInvoice'))).toBeInTheDocument()
  })
})

describe('ContractDetailPage — «Rechnung anfordern» with the plate of the registration (KAN-1379)', () => {
  const open = async (user: User) => {
    await row('plates')
    await user.click(screen.getByRole('button', { name: i18n.t('contractDetail.actions.requestInvoice') }))
    return within(await screen.findByRole('dialog'))
  }
  const press = (user: User, dialog: ReturnType<typeof within>, key = 'submit') => user.click(dialog.getByRole('button', { name: inv(key) }))

  it('shows the plate that is there, asks nothing, and sends nothing but the request', async () => {
    const user = userEvent.setup()
    const fake = backend({ start: registration({ plate: 'ZH 137901', canton: 'ZH' }) })
    const dialog = await open(user)
    expect(dialog.getByTestId('request-invoice-plate')).toHaveTextContent('ZH 137901')
    expect(dialog.getByText(inv('plateFromRegistration'))).toBeInTheDocument()
    expect(dialog.queryByRole('radio')).toBeNull()
    await press(user, dialog)
    expect(await screen.findByText(inv('requestedWithPlate', { plate: 'ZH 137901' }))).toBeInTheDocument()
    expect(fake.callsTo(INVOICE, 'POST')[0]!.body ?? null).toBeNull()
  })

  it('says no news about a plate the car has already', async () => {
    const user = userEvent.setup()
    backend({
      start: registration({ plate: 'ZH 137901', canton: 'ZH' }, { assignedPlate: { plate: 'ZH 137901', canton: 'ZH', validFrom: '2026-12-20' } }),
    })
    await press(user, await open(user))
    expect(await screen.findByText(inv('requested'))).toBeInTheDocument()
  })

  it('answers about the other car of a plate that is there', async () => {
    const user = userEvent.setup()
    const fake = backend({
      start: registration({ plate: 'ZH 137901', canton: 'ZH' }),
      onInvoice: (req) => ((req.body as { moveFrom?: unknown } | undefined)?.moveFrom ? undefined : onAnotherCar()),
    })
    const dialog = await open(user)
    await press(user, dialog)
    expect(await dialog.findByText(i18n.t('vehicleDetail.plates.onOtherVehicle', NAMED))).toBeInTheDocument()
    await press(user, dialog, 'moveSubmit')
    await waitFor(() => expect(fake.callsTo(INVOICE, 'POST')).toHaveLength(2))
    expect(fake.callsTo(INVOICE, 'POST')[1]!.body).toEqual({ moveFrom: [{ plateId: 'p-old', version: 2 }] })
  })

  it('asks as before while the list has none, and not at all «Ohne Einlösung»', async () => {
    const user = userEvent.setup()
    backend()
    const dialog = await open(user)
    expect(dialog.getAllByRole('radio')).toHaveLength(2)
    cleanup()

    const fake = backend({ start: registration({}, { mode: 'none', points: [], open: false }) })
    await screen.findByText(tr('noneHint'))
    await user.click(screen.getByRole('button', { name: i18n.t('contractDetail.actions.requestInvoice') }))
    const without = within(await screen.findByRole('dialog'))
    expect(without.getByText(inv('withoutRegistration'))).toBeInTheDocument()
    expect(without.queryByRole('radio')).toBeNull()
    await press(user, without)
    expect(await screen.findByText(inv('requested'))).toBeInTheDocument()
    expect(fake.callsTo(INVOICE, 'POST')[0]!.body ?? null).toBeNull()
  })

  it('says why when somebody typed the plate on the list meanwhile, and shows it then', async () => {
    const user = userEvent.setup()
    let read = registration()
    backend({
      routes: [{ method: 'GET', match: /^\/sales\/contracts\/k1\/registration$/, handler: () => read }],
      onInvoice: () => status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'invoice_plate_already_set' } } }),
    })
    const dialog = await open(user)
    await user.click(dialog.getByRole('radio', { name: inv('withPlate') }))
    await type(user, dialog)
    read = registration({ plate: 'ZH 5', canton: 'ZH', version: 1 })
    await press(user, dialog)
    expect(await dialog.findByText(i18n.t('apiRefusal.reasons.invoice_plate_already_set'))).toBeInTheDocument()
    expect(await dialog.findByTestId('request-invoice-plate')).toHaveTextContent('ZH 5')
  })
})

describe('ContractDetailPage — a cancelled sale lists what is done (KAN-1379, FR-S-32)', () => {
  const DONE = registration(
    { plate: 'ZH 137901', canton: 'ZH', state: 'done' },
    {
      assignedPlate: { plate: 'ZH 137901', canton: 'ZH', validFrom: '2026-12-20' },
    },
  )
  DONE.points[3] = point('new_registration_doc', { state: 'done', date: '2026-12-20' })
  const LINES = ['Kontrollschilder', 'Eingelöst am 20.12.2026', 'Kontrollschild ZH 137901 dem Fahrzeug zugewiesen ab 20.12.2026']
  const lines = (scope: ReturnType<typeof within>) => scope.getAllByRole('listitem').map((item: HTMLElement) => item.textContent)

  it('on the contract', async () => {
    backend({ contract: { ...SIGNED, status: 'cancelled' } as SalesContractRead, start: DONE })
    const done = within(await screen.findByTestId('registration-done'))
    expect(done.getByText(tr('doneTitle'))).toBeInTheDocument()
    expect(lines(done)).toEqual(LINES)
  })

  it('in the dialog that cancels it, and nothing where nothing is done', async () => {
    const user = userEvent.setup()
    const cancel = async () => {
      await row('plates')
      await user.click(screen.getByRole('button', { name: i18n.t('common.moreActions') }))
      await user.click(await screen.findByRole('menuitem', { name: i18n.t('contractDetail.actions.cancel') }))
      return within(await screen.findByRole('dialog'))
    }
    backend({ start: DONE })
    expect(lines(within(await (await cancel()).findByTestId('registration-done')))).toEqual(LINES)
    cleanup()
    backend()
    const dialog = await cancel()
    expect(dialog.getByText(i18n.t('contractDetail.cancelDialog.whatSigned'))).toBeInTheDocument()
    expect(dialog.queryByTestId('registration-done')).toBeNull()
  })
})
