// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, status, type FakeRoute } from '../../../../test/fakeBackend'
import { beginningsLost, keyByKey } from '../../../../test/keyByKey'
import type { LabourRateProposalRead } from '../../../../api/types'
import { PositionDialog } from './PositionDialog'
import { JOB_ID, LABOUR_BY_TIME, LABOUR_CATEGORIES, LABOUR_FIXED_NO_TIME, ORDER_ID, order, proposal } from '../../test/serviceOrderFixtures'

// KAN-810 criterion 3 (D13): labour by time proposes the rate «which applies here» and names its
// source (check 11); the price typed last leads and is sent with `priceEntered` (check 12); the time
// is typed in the unit in force (work units here, ruling 183) and a position keeps its unit (check 48);
// fixed-price labour is always typed (Anto, Q2).

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const POSITIONS = new RegExp(`^/service-orders/${ORDER_ID}/jobs/${JOB_ID}/positions$`)

function install(options: { proposal?: Partial<LabourRateProposalRead>; post?: FakeRoute['handler'] } = {}) {
  return installFakeBackend([
    { method: 'GET', match: /^\/dealerships\/dealership-1\/labour-rate-categories$/, handler: () => LABOUR_CATEGORIES },
    { method: 'GET', match: /^\/dealerships\/dealership-1$/, handler: () => ({ id: 'dealership-1', vatRate: '8.10' }) },
    { method: 'GET', match: /\/labour-rate-proposal$/, handler: () => proposal(options.proposal) },
    { method: 'POST', match: POSITIONS, handler: options.post ?? (() => order()) },
    { method: 'PATCH', match: /\/positions\/pos-1$/, handler: () => order() },
  ])
}

const field = (label: string) => screen.getByRole('textbox', { name: (name) => name.startsWith(label) })

function renderDialog(position = null as typeof LABOUR_BY_TIME | null) {
  const onSaved = vi.fn()
  renderWithProviders(
    <PositionDialog opened order={{ id: ORDER_ID, version: 3 }} jobId={JOB_ID} position={position} onClose={() => {}} onSaved={onSaved} onReload={() => {}} />,
  )
  return { onSaved }
}

async function chooseCategory(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole('textbox', { name: (name) => name.startsWith(t('serviceOrder.positionDialog.labourCategory')) }))
  await user.click(await screen.findByRole('option', { name: 'Mechanik' }))
}

describe('the position dialog (KAN-810, D13)', () => {
  it('labour by time: the proposal names its source; left as proposed, no price is sent; the time goes in work units', async () => {
    const user = userEvent.setup()
    const backend = install()
    const { onSaved } = renderDialog()

    await user.type(field(t('serviceOrder.positionDialog.text')), 'Jahresservice')
    await chooseCategory(user)

    expect(await screen.findByTestId('rate-proposal')).toHaveTextContent(
      t('serviceOrder.positionDialog.proposalFrom', { source: t('serviceOrder.rateSource.agreement'), date: '01.11.2026' }),
    )
    // The Betrieb works in work units here: the field and the line say so.
    expect(field(t('serviceOrder.positionDialog.quantityIn', { unit: 'AW' }))).toBeInTheDocument()
    expect(screen.getByText(t('serviceOrder.positionDialog.workUnitsPerHour', { count: 12 }))).toBeInTheDocument()
    expect(field(t('serviceOrder.positionDialog.rateNet'))).toHaveValue("CHF 148.00")
    expect(field(t('serviceOrder.positionDialog.rateGross'))).toHaveValue("CHF 159.99")

    await user.type(field(t('serviceOrder.positionDialog.quantityIn', { unit: 'AW' })), '9')
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))

    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    const [post] = backend.callsTo(POSITIONS, 'POST')
    expect(post.body).toEqual({ kind: 'labour_time', text: 'Jahresservice', labourCategoryId: 'cat-1', time: '9', timeUnit: 'work_units' })
    expect(post.headers.get('If-Match')).toBe('3')
    expect(post.headers.get('Idempotency-Key')).toBeTruthy()
  })

  it('a typed gross price leads: it is sent as the price, entered gross; the net shown follows', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderDialog()

    await user.type(field(t('serviceOrder.positionDialog.text')), 'Diagnose')
    await chooseCategory(user)
    await screen.findByTestId('rate-proposal')
    await user.type(field(t('serviceOrder.positionDialog.quantityIn', { unit: 'AW' })), '6')
    const gross = field(t('serviceOrder.positionDialog.rateGross'))
    await user.clear(gross)
    await user.type(gross, '170')
    await user.tab()
    expect(field(t('serviceOrder.positionDialog.rateNet'))).toHaveValue('CHF 157.26')

    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))
    await waitFor(() => expect(backend.callsTo(POSITIONS, 'POST')).toHaveLength(1))
    expect(backend.callsTo(POSITIONS, 'POST')[0].body).toEqual({
      kind: 'labour_time',
      text: 'Diagnose',
      labourCategoryId: 'cat-1',
      time: '6',
      timeUnit: 'work_units',
      unitPrice: '170',
      priceEntered: 'gross',
    })
  })

  it('fixed-price labour is always typed: no proposal, and a save without a price says so and sends nothing', async () => {
    const user = userEvent.setup()
    const backend = install({ proposal: { timeUnit: 'hours', workUnitsPerHour: null } })
    renderDialog()

    await user.type(field(t('serviceOrder.positionDialog.text')), 'Pauschale Bremsen')
    await chooseCategory(user)
    await user.click(screen.getByRole('checkbox', { name: t('serviceOrder.positionDialog.byTime') }))
    expect(screen.queryByTestId('rate-proposal')).not.toBeInTheDocument()
    expect(field(t('serviceOrder.positionDialog.fixedNet'))).toHaveValue('')
    // Never a held-back button (UI/UX Specification, Forms): the submit says what is missing.
    const save = screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') })
    expect(save).toBeEnabled()
    await user.click(save)
    expect(await screen.findByText(t('serviceOrder.positionDialog.missing.price'))).toBeInTheDocument()
    expect(backend.callsTo(POSITIONS, 'POST')).toHaveLength(0)

    await user.type(field(t('serviceOrder.positionDialog.fixedNet')), '250')
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))
    await waitFor(() => expect(backend.callsTo(POSITIONS, 'POST')).toHaveLength(1))
    expect(backend.callsTo(POSITIONS, 'POST')[0].body).toEqual({
      kind: 'labour_fixed',
      text: 'Pauschale Bremsen',
      labourCategoryId: 'cat-1',
      unitPrice: '250',
      priceEntered: 'net',
    })
  })

  it('KAN-950: a change of the position type starts clean; its fields are marked only after its own submit', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderDialog()

    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))
    expect(await screen.findByText(t('serviceOrder.positionDialog.missing.category'))).toBeInTheDocument()

    await user.click(screen.getByRole('radio', { name: t('serviceOrder.positionDialog.kinds.text') }))
    expect(screen.queryByText(t('serviceOrder.positionDialog.missing.text'))).not.toBeInTheDocument()
    expect(screen.queryByText(t('serviceOrder.positionDialog.missing.category'))).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))
    expect(await screen.findByText(t('serviceOrder.positionDialog.missing.text'))).toBeInTheDocument()
    expect(backend.callsTo(POSITIONS, 'POST')).toHaveLength(0)
  })

  it('KAN-950: switching «nach Zeit» off starts clean too', async () => {
    const user = userEvent.setup()
    install({ proposal: { timeUnit: 'hours', workUnitsPerHour: null } })
    renderDialog()

    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))
    expect(await screen.findByText(t('serviceOrder.positionDialog.missing.time'))).toBeInTheDocument()
    await user.click(screen.getByRole('checkbox', { name: t('serviceOrder.positionDialog.byTime') }))
    expect(screen.queryByText(t('serviceOrder.positionDialog.missing.category'))).not.toBeInTheDocument()
    expect(screen.queryByText(t('serviceOrder.positionDialog.missing.text'))).not.toBeInTheDocument()
  })

  it('KAN-950: a new position\'s dialog says what it does, as «Gruppe hinzufügen» does', async () => {
    install()
    renderDialog()
    // Not just «Position»: the title names the action, in German as the user reads it.
    expect(await screen.findByRole('dialog', { name: 'Position hinzufügen' })).toBeInTheDocument()
    for (const lng of ['fr', 'it', 'en']) {
      await i18n.loadLanguages(lng)
      const fixed = i18n.getFixedT(lng)
      expect(fixed('serviceOrder.positionDialog.addTitle')).not.toBe(fixed('serviceOrder.jobs.addPosition'))
    }
  })

  it('a text position carries its description only', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderDialog()

    await user.click(screen.getByRole('radio', { name: t('serviceOrder.positionDialog.kinds.text') }))
    expect(screen.queryByRole('textbox', { name: (name) => name.startsWith(t('serviceOrder.positionDialog.labourCategory')) })).not.toBeInTheDocument()
    await user.type(field(t('serviceOrder.positionDialog.text')), 'Ersatzwagen bis 17 Uhr')
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))
    await waitFor(() => expect(backend.callsTo(POSITIONS, 'POST')).toHaveLength(1))
    expect(backend.callsTo(POSITIONS, 'POST')[0].body).toEqual({ kind: 'text', text: 'Ersatzwagen bis 17 Uhr' })
  })

  it('without a rate here it says so, and a refusal is said in one sentence', async () => {
    const user = userEvent.setup()
    install({
      proposal: { found: false, source: null, unitPrice: null, validFrom: null },
      post: () =>
        status(409, { error: { code: 'conflict', message: 'No labour rate applies', details: { reason: 'service_order_labour_rate_missing' } } }),
    })
    renderDialog()

    await user.type(field(t('serviceOrder.positionDialog.text')), 'Diagnose')
    await chooseCategory(user)
    expect(await screen.findByTestId('rate-proposal')).toHaveTextContent(t('serviceOrder.positionDialog.noProposal'))
    await user.type(field(t('serviceOrder.positionDialog.quantityIn', { unit: 'AW' })), '3')
    await user.type(field(t('serviceOrder.positionDialog.rateNet')), '120')
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))
    expect(await screen.findByRole('alert')).toHaveTextContent(t('apiRefusal.reasons.service_order_labour_rate_missing'))
  })

  // The server's contract (positions._apply_time): a time is taken only in the unit in force at
  // the order's location, else 409 service_order_time_unit_changed. The fake keeps that contract.
  function installUnitContract(unitInForce: 'hours' | 'work_units') {
    return installFakeBackend([
      { method: 'GET', match: /^\/dealerships\/dealership-1\/labour-rate-categories$/, handler: () => LABOUR_CATEGORIES },
      { method: 'GET', match: /^\/dealerships\/dealership-1$/, handler: () => ({ id: 'dealership-1', vatRate: '8.10' }) },
      {
        method: 'GET',
        match: /\/labour-rate-proposal$/,
        handler: () => proposal({ timeUnit: unitInForce, workUnitsPerHour: unitInForce === 'hours' ? null : '12' }),
      },
      {
        method: 'PATCH',
        match: /\/positions\/pos-1$/,
        handler: (req) => {
          const body = req.body as { timeUnit?: string }
          return body.timeUnit !== undefined && body.timeUnit !== unitInForce
            ? status(409, { error: { code: 'conflict', message: 'unit changed', details: { reason: 'service_order_time_unit_changed' } } })
            : order()
        },
      },
    ])
  }

  it('a position keeps its unit while its time is unchanged; a changed time is typed and sent in the unit in force', async () => {
    const user = userEvent.setup()
    // The Betrieb has gone over to hours since; the position was typed in work units (check 48).
    const backend = installUnitContract('hours')
    const { onSaved } = renderDialog(LABOUR_BY_TIME)

    const inWorkUnits = await screen.findByRole('textbox', { name: (name) => name.startsWith(t('serviceOrder.positionDialog.quantityIn', { unit: 'AW' })) })
    expect(inWorkUnits).toHaveValue('9')
    expect(
      await screen.findByText(
        t('serviceOrder.positionDialog.unitMoved', { entry: t('serviceOrder.unitName.work_units'), now: t('serviceOrder.unitName.hours') }),
      ),
    ).toBeInTheDocument()
    await user.clear(inWorkUnits)
    await user.type(screen.getByRole('textbox', { name: (name) => name.startsWith(t('serviceOrder.positionDialog.quantityIn', { unit: 'h' })) }), '1.5')
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))

    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    const [patch] = backend.callsTo(/\/positions\/pos-1$/, 'PATCH')
    expect(patch.body).toEqual({ time: '1.5', timeUnit: 'hours' })
    expect(patch.headers.get('If-Match')).toBe('3')
  })

  it('a change that leaves the time alone sends no unit, and the position keeps its own', async () => {
    const user = userEvent.setup()
    const backend = installUnitContract('hours')
    const { onSaved } = renderDialog(LABOUR_BY_TIME)

    const text = await screen.findByRole('textbox', { name: (name) => name.startsWith(t('serviceOrder.positionDialog.text')) })
    await user.clear(text)
    await user.type(text, 'Jahresservice mit Pollenfilter')
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))

    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(backend.callsTo(/\/positions\/pos-1$/, 'PATCH')[0].body).toEqual({ text: 'Jahresservice mit Pollenfilter' })
  })

  it("the proposal's valid-from is a calendar day under Pacific/Honolulu (ui-formats.md)", async () => {
    const tz = process.env.TZ
    process.env.TZ = 'Pacific/Honolulu'
    try {
      const user = userEvent.setup()
      install()
      renderDialog()
      await chooseCategory(user)
      expect(await screen.findByTestId('rate-proposal')).toHaveTextContent('01.11.2026')
    } finally {
      if (tz === undefined) delete process.env.TZ
      else process.env.TZ = tz
    }
  })

  it('a fixed-price position without a time gets one on edit, in the unit in force', async () => {
    const user = userEvent.setup()
    const backend = installUnitContract('hours')
    const { onSaved } = renderDialog(LABOUR_FIXED_NO_TIME)

    const time = await screen.findByRole('textbox', { name: (name) => name.startsWith(t('serviceOrder.positionDialog.quantityIn', { unit: 'h' })) })
    await waitFor(() => expect(time).toBeEnabled())
    await user.type(time, '2')
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))

    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(backend.callsTo(/\/positions\/pos-1$/, 'PATCH')[0].body).toEqual({ time: '2', timeUnit: 'hours' })
  })

  // positions.change_position: a changed category takes that category's rate for a proposed price
  // and keeps a typed one. The dialog sends accordingly and never decides otherwise.
  async function changeCategory(user: ReturnType<typeof userEvent.setup>) {
    await user.click(await screen.findByRole('textbox', { name: (name) => name.startsWith(t('serviceOrder.positionDialog.labourCategory')) }))
    await user.click(await screen.findByRole('option', { name: 'Karosserie' }))
  }

  it('a changed category keeps a typed price (only the category is sent)', async () => {
    const user = userEvent.setup()
    const backend = installUnitContract('work_units')
    const { onSaved } = renderDialog({ ...LABOUR_BY_TIME, rateSource: 'typed', labourRateId: null })

    await changeCategory(user)
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))

    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(backend.callsTo(/\/positions\/pos-1$/, 'PATCH')[0].body).toEqual({ labourCategoryId: 'cat-2' })
  })

  it('KAN-867: «Vorschlag übernehmen» on a typed rate survives a category change (the new proposal is sent)', async () => {
    const user = userEvent.setup()
    const backend = installUnitContract('work_units')
    const { onSaved } = renderDialog({ ...LABOUR_BY_TIME, rateSource: 'typed', labourRateId: null })

    await user.click(await screen.findByRole('button', { name: t('serviceOrder.positionDialog.useProposal') }))
    await changeCategory(user)
    expect(screen.queryByRole('button', { name: t('serviceOrder.positionDialog.useProposal') })).not.toBeInTheDocument()
    // The new category's proposal (CHF 148.00), not the saved typed rate (CHF 100.00).
    await waitFor(() => expect(field(t('serviceOrder.positionDialog.rateNet'))).toHaveValue('CHF 148.00'))
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))

    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(backend.callsTo(/\/positions\/pos-1$/, 'PATCH')[0].body).toEqual({ labourCategoryId: 'cat-2', unitPrice: null })
  })

  it('KAN-867: «Vorschlag übernehmen», then the category changed and changed back, still sends the proposal', async () => {
    const user = userEvent.setup()
    const backend = installUnitContract('work_units')
    const { onSaved } = renderDialog({ ...LABOUR_BY_TIME, rateSource: 'typed', labourRateId: null })

    await user.click(await screen.findByRole('button', { name: t('serviceOrder.positionDialog.useProposal') }))
    await changeCategory(user)
    await chooseCategory(user)
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))

    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(backend.callsTo(/\/positions\/pos-1$/, 'PATCH')[0].body).toEqual({ unitPrice: null })
  })

  it('a category changed and changed back is no change: the proposed price is not proposed again', async () => {
    const user = userEvent.setup()
    const backend = installUnitContract('work_units')
    const { onSaved } = renderDialog(LABOUR_BY_TIME)

    await changeCategory(user)
    await chooseCategory(user)
    const text = field(t('serviceOrder.positionDialog.text'))
    await user.clear(text)
    await user.type(text, 'Jahresservice')
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))

    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(backend.callsTo(/\/positions\/pos-1$/, 'PATCH')[0].body).toEqual({ text: 'Jahresservice' })
  })

  it('after a failed proposal the time field says the proposal could not be read, not «choose a category»', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      { method: 'GET', match: /^\/dealerships\/dealership-1\/labour-rate-categories$/, handler: () => LABOUR_CATEGORIES },
      { method: 'GET', match: /^\/dealerships\/dealership-1$/, handler: () => ({ id: 'dealership-1', vatRate: '8.10' }) },
      { method: 'GET', match: /\/labour-rate-proposal$/, handler: () => status(500, { error: { code: 'internal', message: 'down' } }) },
    ])
    renderDialog()

    await chooseCategory(user)
    await user.click(screen.getByRole('checkbox', { name: t('serviceOrder.positionDialog.byTime') }))
    await waitFor(() => expect(screen.getAllByText(t('serviceOrder.positionDialog.proposalError')).length).toBeGreaterThan(0))
    expect(screen.queryByText(t('serviceOrder.positionDialog.chooseCategoryFirst'))).not.toBeInTheDocument()
  })

  it("a changed category re-proposes a proposed price (sent as unitPrice: null, the server's proposal)", async () => {
    const user = userEvent.setup()
    const backend = installUnitContract('work_units')
    const { onSaved } = renderDialog(LABOUR_BY_TIME)

    await changeCategory(user)
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))

    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(backend.callsTo(/\/positions\/pos-1$/, 'PATCH')[0].body).toEqual({ labourCategoryId: 'cat-2', unitPrice: null })
  })
  // KAN-851: typed input never vanishes because another field was set — the category; «nach Zeit»
  // turns a rate into a fixed price or back, so a typed figure does not carry across it.
  it('a fixed price typed before the category survives choosing it', async () => {
    const user = userEvent.setup()
    const backend = install({ proposal: { timeUnit: 'hours', workUnitsPerHour: null } })
    renderDialog()

    await user.type(field(t('serviceOrder.positionDialog.text')), 'Pauschale Bremsen')
    await user.click(screen.getByRole('checkbox', { name: t('serviceOrder.positionDialog.byTime') }))
    await user.type(field(t('serviceOrder.positionDialog.fixedNet')), '250')
    await user.tab()
    await chooseCategory(user)
    expect(field(t('serviceOrder.positionDialog.fixedNet'))).toHaveValue('CHF 250.00')

    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))
    await waitFor(() => expect(backend.callsTo(POSITIONS, 'POST')).toHaveLength(1))
    expect(backend.callsTo(POSITIONS, 'POST')[0].body).toEqual({
      kind: 'labour_fixed',
      text: 'Pauschale Bremsen',
      labourCategoryId: 'cat-1',
      unitPrice: '250',
      priceEntered: 'net',
    })
  })

  it('a typed rate survives a category change; toggling «nach Zeit» drops it (a rate is not a fixed price)', async () => {
    const user = userEvent.setup()
    install({ proposal: { timeUnit: 'hours', workUnitsPerHour: null } })
    renderDialog()

    await chooseCategory(user)
    await screen.findByTestId('rate-proposal')
    const gross = field(t('serviceOrder.positionDialog.rateGross'))
    await user.clear(gross)
    await user.type(gross, '170')
    await user.tab()
    await user.click(await screen.findByRole('textbox', { name: (name) => name.startsWith(t('serviceOrder.positionDialog.labourCategory')) }))
    await user.click(await screen.findByRole('option', { name: 'Karosserie' }))
    expect(field(t('serviceOrder.positionDialog.rateGross'))).toHaveValue('CHF 170.00')

    await user.click(screen.getByRole('checkbox', { name: t('serviceOrder.positionDialog.byTime') }))
    expect(field(t('serviceOrder.positionDialog.fixedGross'))).toHaveValue('')
  })

  it('editing a proposed price: a rate typed before the category changes is sent with it, not re-proposed', async () => {
    const user = userEvent.setup()
    const backend = installUnitContract('work_units')
    const { onSaved } = renderDialog(LABOUR_BY_TIME)

    const gross = field(t('serviceOrder.positionDialog.rateGross'))
    await user.clear(gross)
    await user.type(gross, '170')
    await user.tab()
    await changeCategory(user)
    expect(field(t('serviceOrder.positionDialog.rateGross'))).toHaveValue('CHF 170.00')
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))

    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(backend.callsTo(/\/positions\/pos-1$/, 'PATCH')[0].body).toEqual({
      labourCategoryId: 'cat-2',
      unitPrice: '170',
      priceEntered: 'gross',
    })
  })

  it('a price typed and emptied again lets the new category propose its rate', async () => {
    const user = userEvent.setup()
    // Each category answers its own rate, so the figure shown is the new category's.
    const rateOf: Record<string, string> = { 'cat-1': '160.0000', 'cat-2': '148.0000' }
    installFakeBackend([
      { method: 'GET', match: /^\/dealerships\/dealership-1\/labour-rate-categories$/, handler: () => LABOUR_CATEGORIES },
      { method: 'GET', match: /^\/dealerships\/dealership-1$/, handler: () => ({ id: 'dealership-1', vatRate: '8.10' }) },
      {
        method: 'GET',
        match: /\/labour-rate-proposal$/,
        handler: (req) => {
          const id = req.params.get('labourCategoryId') ?? ''
          const net = rateOf[id]
          return proposal({ labourCategoryId: id, timeUnit: 'hours', workUnitsPerHour: null, unitPrice: { amount: net, entered: 'net', vatRate: '8.10', net, gross: net } })
        },
      },
    ])
    renderDialog()

    await chooseCategory(user)
    await screen.findByTestId('rate-proposal')
    const net = field(t('serviceOrder.positionDialog.rateNet'))
    await waitFor(() => expect(net).toHaveValue('CHF 160.00'))
    await user.clear(net)
    await user.tab()
    await user.click(await screen.findByRole('textbox', { name: (name) => name.startsWith(t('serviceOrder.positionDialog.labourCategory')) }))
    await user.click(await screen.findByRole('option', { name: 'Karosserie' }))
    await waitFor(() => expect(field(t('serviceOrder.positionDialog.rateNet'))).toHaveValue('CHF 148.00'))
  })

  it('while the proposal loads, the time field does not ask for a category already chosen', async () => {
    const user = userEvent.setup()
    let answer: (value: unknown) => void = () => {}
    const pending = new Promise((resolve) => {
      answer = resolve
    })
    installFakeBackend([
      { method: 'GET', match: /^\/dealerships\/dealership-1\/labour-rate-categories$/, handler: () => LABOUR_CATEGORIES },
      { method: 'GET', match: /^\/dealerships\/dealership-1$/, handler: () => ({ id: 'dealership-1', vatRate: '8.10' }) },
      { method: 'GET', match: /\/labour-rate-proposal$/, handler: () => pending },
    ])
    renderDialog()

    expect(await screen.findAllByText(t('serviceOrder.positionDialog.chooseCategoryFirst'))).not.toHaveLength(0)
    await chooseCategory(user)
    await waitFor(() => expect(screen.queryByText(t('serviceOrder.positionDialog.chooseCategoryFirst'))).not.toBeInTheDocument())

    answer(proposal())
    expect(await screen.findByTestId('rate-proposal')).toBeInTheDocument()
  })
})

describe('«Prüfung nötig» on a labour position (KAN-815, section 3.6)', () => {
  it('a new labour position sends checkNeeded when ticked', async () => {
    const user = userEvent.setup()
    const backend = install()
    const { onSaved } = renderDialog()

    await user.type(field(t('serviceOrder.positionDialog.text')), 'Bremsen')
    await chooseCategory(user)
    await screen.findByTestId('rate-proposal')
    await user.type(field(t('serviceOrder.positionDialog.quantityIn', { unit: 'AW' })), '9')
    await user.click(screen.getByRole('checkbox', { name: (name) => name.startsWith(t('serviceOrder.positionDialog.checkNeeded')) }))
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))

    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(backend.callsTo(POSITIONS, 'POST')[0].body).toEqual({
      kind: 'labour_time', text: 'Bremsen', labourCategoryId: 'cat-1', time: '9', timeUnit: 'work_units', checkNeeded: true,
    })
  })

  it('a change of the tick alone sends only checkNeeded', async () => {
    const user = userEvent.setup()
    const backend = install()
    const { onSaved } = renderDialog({ ...LABOUR_BY_TIME, checkNeeded: true })

    const tick = await screen.findByRole('checkbox', { name: (name) => name.startsWith(t('serviceOrder.positionDialog.checkNeeded')) })
    expect(tick).toBeChecked()
    await user.click(tick)
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))

    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(backend.callsTo(/\/positions\/pos-1$/, 'PATCH')[0].body).toEqual({ checkNeeded: false })
  })

  it('KAN-891: on a position holding a failed check open, the tick stays and the dialog says why', async () => {
    install()
    renderDialog({ ...LABOUR_BY_TIME, checkNeeded: true, holdsFailedCheck: true })

    const tick = await screen.findByRole('checkbox', { name: (name) => name.startsWith(t('serviceOrder.positionDialog.checkNeeded')) })
    expect(tick).toBeChecked()
    expect(tick).toBeDisabled()
    expect(tick).toHaveAccessibleDescription(t('serviceOrder.positionDialog.checkNeededHeld'))
  })

  it('KAN-891: a ticked position that holds no failed check can still be unticked', async () => {
    install()
    renderDialog({ ...LABOUR_BY_TIME, checkNeeded: true, holdsFailedCheck: false })

    const tick = await screen.findByRole('checkbox', { name: (name) => name.startsWith(t('serviceOrder.positionDialog.checkNeeded')) })
    expect(tick).toBeEnabled()
  })
})

// KAN-1652: the entry stays as typed («0.5» became 5), and a lone «-» is no figure.
describe('the position dialog keeps a figure while it is typed (KAN-1652)', () => {
  it('the time and both prices, key by key', async () => {
    const user = userEvent.setup()
    install()
    renderDialog()
    await user.type(field(t('serviceOrder.positionDialog.text')), 'Diagnose')
    await chooseCategory(user)
    await screen.findByTestId('rate-proposal')
    expect(await beginningsLost(user, field(t('serviceOrder.positionDialog.quantityIn', { unit: 'AW' })))).toEqual([])
    expect(await beginningsLost(user, field(t('serviceOrder.positionDialog.rateGross')), { prefix: 'CHF ' })).toEqual([])
    expect(await beginningsLost(user, field(t('serviceOrder.positionDialog.rateNet')), { prefix: 'CHF ' })).toEqual([])
    // The other price is worked out from a figure, never from a lone «-».
    expect(field(t('serviceOrder.positionDialog.rateGross'))).toHaveValue('')
    await keyByKey(user, field(t('serviceOrder.positionDialog.rateNet')), '0.5')
    expect(field(t('serviceOrder.positionDialog.rateGross'))).toHaveValue('CHF 0.54')
  })

  it('a lone «-» as the time or the price: said at the field, nothing sent; «0,5» is sent as 0.5', async () => {
    const user = userEvent.setup()
    const backend = install()
    const { onSaved } = renderDialog()
    await user.type(field(t('serviceOrder.positionDialog.text')), 'Diagnose')
    await chooseCategory(user)
    await screen.findByTestId('rate-proposal')
    const time = () => field(t('serviceOrder.positionDialog.quantityIn', { unit: 'AW' }))
    const save = () => user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))
    await keyByKey(user, field(t('serviceOrder.positionDialog.rateNet')), '-')
    await keyByKey(user, time(), '-')
    await save()
    expect(await screen.findByText(t('common.notYetANumber'))).toBeInTheDocument()
    expect(time()).toHaveFocus()
    await keyByKey(user, time(), '0,5')
    await save()
    expect(await screen.findByText(t('serviceOrder.positionDialog.missing.price'))).toBeInTheDocument()
    expect(backend.callsTo(POSITIONS, 'POST')).toHaveLength(0)

    await keyByKey(user, field(t('serviceOrder.positionDialog.rateNet')), '148')
    await save()
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(backend.callsTo(POSITIONS, 'POST')[0].body).toMatchObject({ time: '0.5', unitPrice: '148', priceEntered: 'net' })
  })

  it('at a fixed price the time may stay empty: a lone «-» in it is refused, not left out', async () => {
    const user = userEvent.setup()
    const backend = install({ proposal: { timeUnit: 'hours', workUnitsPerHour: null } })
    renderDialog()
    await user.type(field(t('serviceOrder.positionDialog.text')), 'Pauschale Bremsen')
    await chooseCategory(user)
    await user.click(screen.getByRole('checkbox', { name: t('serviceOrder.positionDialog.byTime') }))
    await user.type(field(t('serviceOrder.positionDialog.fixedNet')), '250')
    const time = field(t('serviceOrder.positionDialog.quantityIn', { unit: 'h' }))
    await keyByKey(user, time, '-')
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))
    expect(await screen.findByText(t('common.notYetANumber'))).toBeInTheDocument()
    await waitFor(() => expect(time).toHaveValue('-'))
    expect(backend.callsTo(POSITIONS, 'POST')).toHaveLength(0)

    await user.clear(time)
    await user.click(screen.getByRole('button', { name: t('serviceOrder.positionDialog.save') }))
    await waitFor(() => expect(backend.callsTo(POSITIONS, 'POST')).toHaveLength(1))
    expect(backend.callsTo(POSITIONS, 'POST')[0].body).not.toHaveProperty('time')
  })
})
