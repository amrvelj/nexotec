// @vitest-environment jsdom
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_GATED_CAPABILITIES, BETRIEBS_ADMIN_SESSION, installFakeBackend, status, type FakeRequest, type FakeRoute } from '../../../test/fakeBackend'
import { contact } from '../../../test/fixtures'
import { enterDate, typedDay } from '../../../test/enterDate'
import type {
  SalesContractRead,
  SalesContractRegistrationPointRead,
  SalesContractRegistrationPointUpdate,
  SalesContractRegistrationRead,
} from '../../../api/types'
import { todayLocalIsoDate } from '../../../shared/format'
import { ContractDetailPage } from './ContractDetailPage'

// KAN-1378 (HO-04; H-6, H-7, H-9, H-10): the block «Einlösung» in the region «Übergabe» — who
// registers the car, the fixed points, each saved on its own under its own version, the keeper and
// the remark. A car without its vehicle record takes no point, and the note says why.

const SIGNED = {
  id: 'k1', contractNumber: 'C-000001', offerNumber: 'O-000001', status: 'confirmed', version: 4,
  contactId: 'cust-1', contactLabel: 'Ursula Vogt', vehicleSource: 'stock', vehicleLabel: 'Seat Leon',
  grossPrice: '32000.00', tradeInValue: null, payable: null, margin: null, financing: null,
  isInvoiceable: true, isLegacy: false,
} as unknown as SalesContractRead

type Code = SalesContractRegistrationPointRead['code']

const point = (code: Code, over: Partial<SalesContractRegistrationPointRead> = {}): SalesContractRegistrationPointRead => ({
  code, state: 'open', optional: false, date: null, insurer: null, plateKind: null,
  previousDocumentReceived: false, expired: false, closedAt: null, closedByLabel: null, version: 0, ...over,
})

const GARAGE: SalesContractRegistrationRead = {
  contractId: 'k1', mode: 'garage', keeperContactId: null, keeperLabel: null, remark: null, vehicleKnown: true,
  paper: 'cancelled_registration', open: true, version: 0, updatedAt: null,
  points: [point('insurance'), point('papers_in'), point('plates'), point('new_registration_doc')],
}

const REGISTRATION = /^\/sales\/contracts\/k1\/registration$/
const POINT = /^\/sales\/contracts\/k1\/registration\/points\/(\w+)$/
const tr = (key: string, params?: Record<string, unknown>) => i18n.t(`contractDetail.registration.${key}`, params ?? {})

/** A role that reads contracts and may not write them. */
const READER: FakeRoute = {
  ...BETRIEBS_ADMIN_SESSION,
  handler: (req) => ({
    ...(BETRIEBS_ADMIN_SESSION.handler(req) as object),
    writableCapabilities: ALL_GATED_CAPABILITIES.filter((capability) => capability !== 'sales_contracts'),
    isActiveDealershipManager: false,
  }),
}

/** The registration as the server keeps it: a saved point is replaced, stamped and counted up. */
function backend(start: SalesContractRegistrationRead, onPoint?: (req: FakeRequest) => unknown, routes: FakeRoute[] = []) {
  let current = start
  return installFakeBackend([
    ...routes,
    { match: /^\/sales\/contracts\/k1$/, handler: () => SIGNED },
    { match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [] }) },
    {
      match: /^\/sales\/contracts\/k1\/handover$/,
      handler: () => ({ contractId: 'k1', deliveryDate: null, deliveryTime: null, deliveryTentative: false, version: 0 }),
    },
    { method: 'GET', match: REGISTRATION, handler: () => current },
    {
      method: 'PATCH',
      match: REGISTRATION,
      handler: (req) => {
        const change = req.body as Partial<SalesContractRegistrationRead>
        const keeperLabel = 'keeperContactId' in change ? (change.keeperContactId ? 'Nora Keller' : null) : current.keeperLabel
        const points =
          change.mode === 'buyer' ? [point('buyer_papers_given'), point('plates', { optional: true })] : change.mode === 'none' ? [] : current.points
        current = { ...current, ...change, keeperLabel, points, open: change.mode !== 'none', version: (current.version ?? 0) + 1 }
        return current
      },
    },
    {
      method: 'PUT',
      match: POINT,
      handler: async (req) => {
        const refused = await onPoint?.(req)
        if (refused) return refused
        const code = POINT.exec(req.pathname)![1] as Code
        const body = req.body as SalesContractRegistrationPointUpdate
        const before = current.points.find((p) => p.code === code) ?? point(code)
        const closed = body.state !== 'open'
        const saved = {
          ...before, ...body, version: (before.version ?? 0) + 1,
          closedAt: closed ? '2026-12-20T20:00:00Z' : null, closedByLabel: closed ? 'Sara Seller' : null,
        } as SalesContractRegistrationPointRead
        current = {
          ...current,
          points: current.points.some((p) => p.code === code)
            ? current.points.map((p) => (p.code === code ? saved : p))
            : [...current.points.slice(0, -1), saved, ...current.points.slice(-1)],
        }
        return current
      },
    },
    { match: /^\/contacts$/, handler: () => ({ items: [contact({ id: 'cust-9', firstName: 'Nora', lastName: 'Keller' })], nextCursor: null }) },
  ])
}

function renderPage() {
  renderWithProviders(
    <Routes>
      <Route path="/sales/contracts/:id" element={<ContractDetailPage />} />
    </Routes>,
    { route: '/sales/contracts/k1' },
  )
}

const block = async () => {
  await screen.findByRole('radiogroup', { name: tr('who') })
  return within(screen.getByTestId('handover-registration'))
}
const row = async (code: Code) => within(await screen.findByTestId(`registration-point-${code}`))
const codes = () => screen.getAllByTestId(/^registration-point-/).map((el) => el.dataset.testid!.replace('registration-point-', ''))
const puts = (fake: ReturnType<typeof backend>) =>
  fake.callsTo(POINT, 'PUT').map((c) => [c.pathname.split('/').pop(), c.headers.get('If-Match'), c.body])

// Date-only values read the same in a browser west of UTC.
let tz: string | undefined
beforeAll(() => {
  tz = process.env.TZ
  process.env.TZ = 'Pacific/Honolulu'
})
afterAll(() => {
  if (tz === undefined) delete process.env.TZ
  else process.env.TZ = tz
})
afterEach(() => cleanup())

describe('ContractDetailPage — the block «Einlösung» (KAN-1378)', () => {
  it('shows the garage’s list, named by the car’s paper, and that papers are open', async () => {
    backend(GARAGE)
    renderPage()
    const registration = await block()
    expect(registration.getByRole('radio', { name: 'Garage löst ein' })).toBeChecked()
    expect(registration.getByText('Papiere offen')).toBeInTheDocument()
    expect(codes()).toEqual(['insurance', 'papers_in', 'plates', 'new_registration_doc'])
    expect((await row('papers_in')).getByRole('checkbox', { name: 'Annullierter Fahrzeugausweis vorhanden' })).not.toBeChecked()
    expect(registration.getByText('Der Käufer ist der Halter.')).toBeInTheDocument()
  })

  it('saves two ticks one after the other, each under its own point’s version, and says who and when', async () => {
    const user = userEvent.setup()
    const fake = backend({ ...GARAGE, points: GARAGE.points.map((p) => (p.code === 'papers_in' ? { ...p, version: 3 } : p)) })
    renderPage()
    const insurance = await row('insurance')
    enterDate(insurance.getByLabelText('Datum des Nachweises'), '2026-12-18')
    await user.type(insurance.getByLabelText('Versicherung'), 'AXA')
    await user.click(insurance.getByRole('checkbox'))
    await user.click((await row('papers_in')).getByRole('checkbox'))

    await waitFor(() =>
      expect(puts(fake)).toEqual([
        ['insurance', '0', { state: 'done', date: '2026-12-18', insurer: 'AXA' }],
        ['papers_in', '3', { state: 'done' }],
      ]),
    )
    await waitFor(() => expect(screen.getAllByText('am 20.12.2026 von Sara Seller')).toHaveLength(2))
    expect(insurance.getByRole('checkbox')).toBeChecked()

    // Taken back: open again, without the name.
    await user.click(insurance.getByRole('checkbox'))
    await waitFor(() => expect(puts(fake)[2]).toEqual(['insurance', '1', { state: 'open', date: '2026-12-18', insurer: 'AXA' }]))
    await waitFor(() => expect(insurance.queryByText(/Sara Seller/)).toBeNull())
  })

  it('fills in today for «Eingelöst am» and asks for a day that was cleared', async () => {
    const user = userEvent.setup()
    const fake = backend(GARAGE)
    renderPage()
    const doc = await row('new_registration_doc')
    const day = doc.getByLabelText('Eingelöst am')
    expect(day).toHaveValue(typedDay(todayLocalIsoDate()))
    expect(doc.queryByRole('button', { name: /^Speichern/ })).toBeNull()

    enterDate(day, '')
    await user.click(doc.getByRole('checkbox'))
    expect(await doc.findByText('Geben Sie das Datum ein.')).toBeInTheDocument()
    expect(puts(fake)).toEqual([])

    enterDate(day, '2026-12-01')
    await user.click(doc.getByRole('checkbox'))
    await waitFor(() => expect(puts(fake)).toEqual([['new_registration_doc', '0', { state: 'done', date: '2026-12-01' }]]))
    // A wrong day is corrected on the done point, by its own «Speichern».
    enterDate(day, '2026-12-02')
    await user.click(await doc.findByRole('button', { name: 'Speichern: Neuer Fahrzeugausweis erhalten' }))
    await waitFor(() => expect(puts(fake)[1]).toEqual(['new_registration_doc', '1', { state: 'done', date: '2026-12-02' }]))
  })

  it('holds every save of a point while its date cannot be read (KAN-1045)', async () => {
    const user = userEvent.setup()
    const fake = backend(GARAGE)
    renderPage()
    const insurance = await row('insurance')
    const day = insurance.getByLabelText('Datum des Nachweises')
    await user.type(day, '31.02.2026')
    await user.click(insurance.getByRole('checkbox'))
    expect(insurance.getByRole('alert')).toHaveTextContent(i18n.t('common.dateInput.invalid'))
    expect(day).toHaveFocus()
    await user.click(insurance.getByRole('button', { name: /^Speichern/ }))
    expect(puts(fake)).toEqual([])
  })

  it('marks an insurance proof past its thirty days and says when nothing changed', async () => {
    const user = userEvent.setup()
    const fake = backend({ ...GARAGE, points: [point('insurance', { state: 'done', date: '2026-11-01', insurer: 'AXA', expired: true, version: 1 })] })
    renderPage()
    const insurance = await row('insurance')
    expect(insurance.getByText('abgelaufen')).toBeInTheDocument()
    await user.click(insurance.getByRole('button', { name: /^Speichern/ }))
    expect(insurance.getByRole('status')).toHaveTextContent(i18n.t('common.noChanges'))
    expect(puts(fake)).toEqual([])
  })

  it('sets a point to «entfällt» and takes it back', async () => {
    const user = userEvent.setup()
    const fake = backend(GARAGE)
    renderPage()
    const papers = await row('papers_in')
    await user.click(papers.getByRole('button', { name: 'Entfällt: Annullierter Fahrzeugausweis vorhanden' }))
    expect(await papers.findByText('entfällt')).toBeInTheDocument()
    await user.click(papers.getByRole('button', { name: 'Zurücknehmen: Annullierter Fahrzeugausweis vorhanden' }))
    await waitFor(() => expect(puts(fake).map(([, version, body]) => [version, body])).toEqual([
      ['0', { state: 'not_applicable' }], ['1', { state: 'open' }],
    ]))
  })

  it('keeps the kind of the plates and, with the buyer’s own, the previous car’s document', async () => {
    const user = userEvent.setup()
    const fake = backend(GARAGE)
    renderPage()
    const plates = await row('plates')
    expect(plates.queryByLabelText('Fahrzeugausweis des bisherigen Fahrzeugs erhalten')).toBeNull()
    await user.click(plates.getByRole('radio', { name: 'Eigene des Käufers' }))
    await user.click(await plates.findByLabelText('Fahrzeugausweis des bisherigen Fahrzeugs erhalten'))
    await waitFor(() => expect(puts(fake)).toEqual([
      ['plates', '0', { state: 'open', plateKind: 'own', previousDocumentReceived: false, plate: null, canton: null }],
      ['plates', '1', { state: 'open', plateKind: 'own', previousDocumentReceived: true, plate: null, canton: null }],
    ]))
  })

  it('adds the MFK by hand, once', async () => {
    const user = userEvent.setup()
    const fake = backend(GARAGE)
    renderPage()
    await user.click((await block()).getByRole('button', { name: 'MFK hinzufügen' }))
    expect((await row('mfk')).getByLabelText('MFK am')).toBeInTheDocument()
    expect(puts(fake)).toEqual([['mfk', '0', { state: 'open' }]])
    expect(screen.queryByRole('button', { name: 'MFK hinzufügen' })).toBeNull()
  })

  it('changes who registers: the buyer’s two points, or no list at all', async () => {
    const user = userEvent.setup()
    const fake = backend(GARAGE)
    renderPage()
    const registration = await block()
    await user.click(registration.getByRole('radio', { name: 'Kunde löst selbst ein' }))
    await waitFor(() => expect(codes()).toEqual(['buyer_papers_given', 'plates']))
    expect((await row('plates')).getByText('freiwillig')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'MFK hinzufügen' })).toBeNull()

    await user.click(registration.getByRole('radio', { name: 'Ohne Einlösung' }))
    await waitFor(() => expect(screen.queryByTestId(/^registration-point-/)).toBeNull())
    expect(registration.queryByText('Papiere offen')).toBeNull()
    expect(fake.callsTo(REGISTRATION, 'PATCH').map((c) => [c.headers.get('If-Match'), c.body])).toEqual([
      ['0', { mode: 'buyer' }], ['1', { mode: 'none' }],
    ])
  })

  it('names a keeper other than the buyer and takes him off again', async () => {
    const user = userEvent.setup()
    const fake = backend(GARAGE)
    renderPage()
    const keeper = within((await block()).getByTestId('registration-keeper'))
    await user.click(keeper.getByRole('button', { name: 'Halter wählen' }))
    const dialog = within(await screen.findByRole('dialog'))
    await user.type(dialog.getByRole('textbox'), 'Nora')
    await user.click(await dialog.findByText('Nora Keller'))
    expect(await keeper.findByRole('link', { name: 'Nora Keller' })).toHaveAttribute('href', '/contacts/cust-9')
    await user.click(keeper.getByRole('button', { name: 'Käufer ist Halter' }))
    expect(await keeper.findByText('Der Käufer ist der Halter.')).toBeInTheDocument()
    expect(fake.callsTo(REGISTRATION, 'PATCH').map((c) => c.body)).toEqual([{ keeperContactId: 'cust-9' }, { keeperContactId: null }])
  })

  it('saves the remark, and says when nothing changed', async () => {
    const user = userEvent.setup()
    const fake = backend(GARAGE)
    renderPage()
    const remark = within((await block()).getByTestId('registration-remark'))
    await user.click(remark.getByRole('button'))
    expect(remark.getByRole('status')).toHaveTextContent(i18n.t('common.noChanges'))
    await user.type(remark.getByRole('textbox'), 'Schilder im Tresor')
    await user.click(remark.getByRole('button'))
    await waitFor(() => expect(fake.callsTo(REGISTRATION, 'PATCH').map((c) => c.body)).toEqual([{ remark: 'Schilder im Tresor' }]))
  })

  // Each control saves on its own, so a second one is pressed while the first is still on its way.
  it.each([
    { said: 'the seller’s own quick second save is stored', foreignBefore: 0, versions: ['1', '2'], refused: false },
    { said: 'a save by somebody else between the two is still refused', foreignBefore: 2, versions: ['1', '2'], refused: true },
    { said: 'a save by somebody else before both refuses both', foreignBefore: 1, versions: ['1', '1'], refused: true },
  ])('$said', async ({ foreignBefore, versions, refused }) => {
    const user = userEvent.setup()
    let current: SalesContractRegistrationRead = { ...GARAGE, version: 1, keeperContactId: 'cust-9', keeperLabel: 'Nora Keller' }
    let arrived = 0
    let answerFirst = () => {}
    const firstMayAnswer = new Promise<void>((resolve) => { answerFirst = resolve })
    const fake = backend(GARAGE, undefined, [
      { method: 'GET', match: REGISTRATION, handler: () => current },
      {
        method: 'PATCH',
        match: REGISTRATION,
        handler: async (req) => {
          arrived += 1
          if (arrived === foreignBefore) current = { ...current, version: (current.version ?? 0) + 1 }
          if (arrived === 1) await firstMayAnswer
          if (req.headers.get('If-Match') !== String(current.version)) {
            return status(409, { error: { code: 'conflict', message: 'english, never shown', details: { currentVersion: current.version } } })
          }
          current = { ...current, ...(req.body as object), version: (current.version ?? 0) + 1 }
          return current
        },
      },
    ])
    renderPage()
    const registration = await block()
    const remark = within(registration.getByTestId('registration-remark'))
    await user.type(remark.getByRole('textbox'), 'Schilder im Tresor')
    await user.click(registration.getByRole('button', { name: 'Käufer ist Halter' }))
    await user.click(remark.getByRole('button', { name: /^Speichern/ }))
    answerFirst()

    const patches = () => fake.callsTo(REGISTRATION, 'PATCH')
    await waitFor(() => expect(patches()).toHaveLength(2))
    expect(patches().map((c) => [c.headers.get('If-Match'), c.body])).toEqual([
      [versions[0], { keeperContactId: null }], [versions[1], { remark: 'Schilder im Tresor' }],
    ])
    await waitFor(() => expect(remark.getByRole('button', { name: /^Speichern/ })).toBeEnabled())
    if (refused) expect(await remark.findByRole('alert')).toHaveTextContent('in der Zwischenzeit geändert')
    else expect(remark.queryByRole('alert')).toBeNull()
    expect(current.remark).toBe(refused ? null : 'Schilder im Tresor')
    expect(remark.getByRole('textbox')).toHaveValue('Schilder im Tresor')
  })

  // A tick and a choice stay in the seller's hands while they are saved: shown as pressed, never disabled.
  it('sends a second press after the first, and shows the last one', async () => {
    const user = userEvent.setup()
    const waiting: (() => void)[] = []
    const answerNext = async () => {
      await waitFor(() => expect(waiting).toHaveLength(1))
      waiting.shift()!()
    }
    const fake = backend(GARAGE, () => new Promise<void>((resolve) => waiting.push(resolve)))
    renderPage()
    const box = (await row('papers_in')).getByRole('checkbox')
    await user.click(box)
    expect(box).toBeChecked()
    await user.click(box)
    expect(box).not.toBeChecked()
    await answerNext()
    await answerNext()
    await waitFor(() => expect(screen.getByTestId('registration-point-papers_in')).not.toHaveTextContent('Sara Seller'))
    expect(box).not.toBeChecked()

    const plates = await row('plates')
    await user.click(plates.getByRole('radio', { name: 'Eigene des Käufers' }))
    await user.click(plates.getByLabelText('Fahrzeugausweis des bisherigen Fahrzeugs erhalten'))
    await user.click(plates.getByRole('checkbox', { name: 'Kontrollschilder' }))
    for (let i = 0; i < 3; i += 1) await answerNext()
    await waitFor(() => expect(plates.getByText('am 20.12.2026 von Sara Seller')).toBeInTheDocument())

    expect(puts(fake)).toEqual([
      ['papers_in', '0', { state: 'done' }],
      ['papers_in', '1', { state: 'open' }],
      ['plates', '0', { state: 'open', plateKind: 'own', previousDocumentReceived: false, plate: null, canton: null }],
      ['plates', '1', { state: 'open', plateKind: 'own', previousDocumentReceived: true, plate: null, canton: null }],
      ['plates', '2', { state: 'done', plateKind: 'own', previousDocumentReceived: true, plate: null, canton: null }],
    ])
    expect(screen.queryByText(/in der Zwischenzeit geändert/)).toBeNull()
  })

  it('says only what applies now: a refusal goes when the next press is held at the field', async () => {
    const user = userEvent.setup()
    const future = { reason: 'registration_day_future', code: 'new_registration_doc', date: '2099-01-01' }
    const fake = backend(GARAGE, () => status(422, { error: { code: 'unprocessable_entity', message: 'english', details: future } }))
    renderPage()
    const doc = await row('new_registration_doc')
    const day = doc.getByLabelText('Eingelöst am')
    enterDate(day, '2099-01-01')
    await user.click(doc.getByRole('checkbox'))
    expect(await doc.findByRole('alert')).toHaveTextContent('Zukunft')
    expect(day).toHaveValue('01.01.2099')

    enterDate(day, '')
    await user.click(doc.getByRole('checkbox'))
    expect(await doc.findByText('Geben Sie das Datum ein.')).toBeInTheDocument()
    expect(doc.queryByRole('alert')).toBeNull()
    expect(puts(fake)).toHaveLength(1)
  })

  it('takes no point while the car has no vehicle record, and says why', async () => {
    backend({ ...GARAGE, vehicleKnown: false, paper: null })
    renderPage()
    const registration = await block()
    const note = registration.getByText(tr('vehicleUnknown')).closest('[role="alert"]') as HTMLElement
    for (const code of ['insurance', 'papers_in', 'plates', 'new_registration_doc'] as Code[]) {
      const box = (await row(code)).getByRole('checkbox')
      expect(box).toBeDisabled()
      expect(box).toHaveAccessibleDescription(note.textContent ?? '')
    }
    expect((await row('papers_in')).getByRole('checkbox', { name: 'Fahrzeugpapier zur Einlösung vorhanden' })).toBeInTheDocument()
    expect(registration.queryByRole('button', { name: /Entfällt|MFK/ })).toBeNull()
    // Who registers, the keeper and the handover date still work.
    expect(registration.getByRole('radio', { name: 'Ohne Einlösung' })).toBeEnabled()
    expect(registration.getByRole('button', { name: 'Halter wählen' })).toBeEnabled()
  })

  it('says why a point was refused, beside it, and shows what stands now', async () => {
    const user = userEvent.setup()
    const fake = backend(GARAGE, () =>
      status(409, { error: { code: 'conflict', message: 'english, never shown', details: { reason: 'registration_point_not_listed', code: 'papers_in' } } }),
    )
    renderPage()
    const papers = await row('papers_in')
    await user.click(papers.getByRole('checkbox'))
    expect(await papers.findByRole('alert')).toHaveTextContent(i18n.t('apiRefusal.reasons.registration_point_not_listed'))
    await waitFor(() => expect(fake.callsTo(REGISTRATION, 'GET')).toHaveLength(2))
    expect(papers.getByRole('checkbox')).not.toBeChecked()
  })

  it('is read, not written, without the right to write contracts', async () => {
    const points = [point('insurance', { state: 'done', date: '2026-12-18', insurer: 'AXA', version: 1 }), point('plates')]
    backend({ ...GARAGE, remark: 'Schilder im Tresor', points }, undefined, [READER])
    renderPage()
    const insurance = await row('insurance')
    // KAN-1649: a mark, not a disabled box.
    expect(insurance.getByRole('img', { name: i18n.t('common.yes') })).toBeInTheDocument()
    expect((await row('plates')).getByRole('img', { name: i18n.t('common.no') })).toBeInTheDocument()
    expect(within(screen.getByTestId('handover-registration')).queryByRole('checkbox')).toBeNull()
    expect(insurance.getByText('Datum des Nachweises: 18.12.2026 · AXA')).toBeInTheDocument()
    const registration = within(screen.getByTestId('handover-registration'))
    expect(registration.queryAllByRole('button')).toHaveLength(0)
    expect(registration.queryByRole('radio')).toBeNull()
    expect(registration.getByText(/Schilder im Tresor/)).toBeInTheDocument()
  })
})
