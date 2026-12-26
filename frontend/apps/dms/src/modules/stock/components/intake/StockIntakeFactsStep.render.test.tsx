// @vitest-environment jsdom
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { useLocation } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, status, type FakeRoute } from '../../../../test/fakeBackend'
import { CODED_REFERENCE_ROUTES, configurationRead, pickCodedFields } from '../../../vehicle/test/configuratorFixtures'
import { AddToPipelineButton } from '../AddToPipelineButton'
import { NO_INTAKE_FACTS, StockIntakeFactsStep, type IntakeFacts, type IntakeFactsTyped } from './StockIntakeFactsStep'
import type { ConfigurationRead } from '../../../../api/types'
import { enterDate } from '../../../../test/enterDate'

// KAN-1263 (Anto, 23.12.2026, answers 6, 7 and 10) — the take-in's second step, «Angaben fürs
// Lager», after the configurator saved the configuration: «Letzte MFK», «Vorbesitzer» and
// «Serviceheft lückenlos» for an Occasion only, «Standort» and «Interne Bemerkung» for every car.
// «Ins Lager aufnehmen» creates the stock car and the user lands on its page; no step of the
// take-in offers the purchase or publishing (exit criterion 2).

vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize()
    return {
      getVirtualItems: () => Array.from({ length: count }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
    }
  },
}))

const HAUPTSITZ = { id: 'loc-1', name: 'Demo Garage AG, Zürich' }
const HALLE = { id: 'loc-2', name: 'Lagerhalle Schlieren' }
const locationsRoute = (items: unknown[]): FakeRoute => ({ method: 'GET', match: /^\/dealerships\/[^/]+\/locations$/, handler: () => ({ items }) })

const OCCASION = configurationRead({ id: 'cfg-used', mode: 'record', brandDisplayName: 'Mazda', modelGroupName: 'CX-30', variantName: '2.0 e-Skyactiv G 150', mileageKm: 48900, firstRegistrationDate: '2020-07-14' })
const NEUWAGEN = configurationRead({ id: 'cfg-new', mode: 'build', brandDisplayName: 'VW', modelGroupName: 'ID.4', variantName: 'Pure 52 kWh' })

const mainAction = () => screen.getByRole('button', { name: 'Ins Lager aufnehmen' })
const purchaseOrPublishing = () => [...screen.queryAllByRole('button'), ...screen.queryAllByRole('link')].filter((el) => /Einkauf|publizier|Inserat/i.test(el.textContent ?? ''))

function Step({ configuration, onTakeIn = vi.fn() }: { configuration: ConfigurationRead; onTakeIn?: (facts: IntakeFacts) => void }) {
  const [typed, setTyped] = useState<IntakeFactsTyped>(NO_INTAKE_FACTS)
  return (
    <StockIntakeFactsStep
      configuration={configuration}
      typed={typed}
      onTyped={setTyped}
      onBack={vi.fn()}
      onTakeIn={onTakeIn}
      saving={false}
      refusal={null}
      leaveTo={(then) => then()}
      onShowInStock={vi.fn()}
      onClose={vi.fn()}
    />
  )
}

describe('«Angaben fürs Lager» — the fields (KAN-1263)', () => {
  it('asks an Occasion for its three facts, then «Standort» and the remark, in the board\'s order', async () => {
    installFakeBackend([locationsRoute([HAUPTSITZ, HALLE])])
    renderWithProviders(<Step configuration={OCCASION} />)

    expect(screen.getByRole('heading', { name: 'Angaben fürs Lager' })).toBeInTheDocument()
    expect(screen.getByText('Mazda CX-30 2.0 e-Skyactiv G 150')).toBeInTheDocument()
    const standort = await screen.findByRole('textbox', { name: 'Standort' })
    const fields = [
      screen.getByLabelText('Letzte MFK'),
      screen.getByRole('textbox', { name: 'Vorbesitzer' }),
      screen.getByRole('checkbox', { name: 'Serviceheft lückenlos' }),
      standort,
      screen.getByRole('textbox', { name: 'Interne Bemerkung (freiwillig)' }),
    ]
    for (let i = 1; i < fields.length; i += 1) {
      expect(fields[i - 1].compareDocumentPosition(fields[i]) & Node.DOCUMENT_POSITION_FOLLOWING, `field ${i}`).toBeTruthy()
    }
    expect(fields[0]).toHaveAttribute('placeholder', 'TT.MM.JJJJ')
    expect(fields[4]).toHaveAttribute('placeholder', 'z. B. Kratzer Heckklappe')
    // Kilometerstand and Erstinverkehrsetzung stay where the configurator asks them.
    expect(screen.queryByLabelText(i18n.t('configurator.summary.mileage'))).not.toBeInTheDocument()
  })

  it('asks a Neuwagen for «Standort» and the remark only', async () => {
    installFakeBackend([locationsRoute([HAUPTSITZ, HALLE])])
    renderWithProviders(<Step configuration={NEUWAGEN} />)

    expect(await screen.findByRole('textbox', { name: 'Standort' })).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: 'Interne Bemerkung (freiwillig)' })).toHaveAttribute(
      'placeholder',
      'z. B. Bestellung beim Importeur, Liefertermin KW 4',
    )
    expect(screen.queryByLabelText('Letzte MFK')).not.toBeInTheDocument()
    expect(screen.queryByRole('textbox', { name: 'Vorbesitzer' })).not.toBeInTheDocument()
    expect(screen.queryByRole('checkbox', { name: 'Serviceheft lückenlos' })).not.toBeInTheDocument()
  })

  it('the bar carries the way out, «Zurück» and the one act; nothing offers the purchase or publishing', async () => {
    installFakeBackend([locationsRoute([])])
    renderWithProviders(<Step configuration={OCCASION} />)

    const bar = mainAction().closest('[data-process-bar]') as HTMLElement
    expect(within(bar).getByRole('button', { name: i18n.t('common.cancel') })).toBeInTheDocument()
    expect(within(bar).getByRole('button', { name: 'Zurück' })).toBeInTheDocument()
    expect(within(bar).getByText('Alles da. Einkauf und Verkaufspreis kommen später.')).toBeInTheDocument()
    expect(mainAction()).toHaveAttribute('data-ready', 'true')
    expect(mainAction()).toBeEnabled()
    // The only filled button is the bar's; no tab strip, no «Weiter zum Einkauf» (Anto, 10.12.2026).
    expect(document.querySelectorAll('button[data-variant="filled"]')).toHaveLength(1)
    expect(screen.queryByRole('tablist')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Weiter/ })).not.toBeInTheDocument()
    expect(purchaseOrPublishing()).toEqual([])
  })
})

describe('«Angaben fürs Lager» — «Standort» (answer 10)', () => {
  it('is preselected when the Betrieb has exactly one location, and sent', async () => {
    const user = userEvent.setup()
    const onTakeIn = vi.fn()
    installFakeBackend([locationsRoute([HAUPTSITZ])])
    renderWithProviders(<Step configuration={NEUWAGEN} onTakeIn={onTakeIn} />)

    expect(await screen.findByRole('textbox', { name: 'Standort' })).toHaveValue('Demo Garage AG, Zürich')
    await user.click(mainAction())
    expect(onTakeIn).toHaveBeenCalledWith({ locationId: 'loc-1', internalNote: null })
  })

  it('is empty with several locations: optional, sent as none until one is chosen', async () => {
    const user = userEvent.setup()
    const onTakeIn = vi.fn()
    installFakeBackend([locationsRoute([HAUPTSITZ, HALLE])])
    renderWithProviders(<Step configuration={NEUWAGEN} onTakeIn={onTakeIn} />)

    const standort = await screen.findByRole('textbox', { name: 'Standort' })
    expect(standort).toHaveValue('')
    expect(mainAction()).toHaveAttribute('data-ready', 'true')
    await user.click(mainAction())
    expect(onTakeIn).toHaveBeenLastCalledWith({ locationId: null, internalNote: null })

    await user.click(standort)
    await user.click(await screen.findByRole('option', { name: 'Lagerhalle Schlieren' }))
    await user.click(mainAction())
    expect(onTakeIn).toHaveBeenLastCalledWith({ locationId: 'loc-2', internalNote: null })
  })

  it('is not asked where the Betrieb has no location, or the role may not read them', async () => {
    const user = userEvent.setup()
    const onTakeIn = vi.fn()
    const backend = installFakeBackend([{ method: 'GET', match: /^\/dealerships\/[^/]+\/locations$/, handler: () => status(403, { error: { code: 'forbidden', message: 'x', details: null } }) }])
    renderWithProviders(<Step configuration={NEUWAGEN} onTakeIn={onTakeIn} />)

    await waitFor(() => expect(backend.callsTo(/\/locations$/)).toHaveLength(1))
    expect(backend.callsTo(/\/locations$/)[0].params.get('active')).toBe('true')
    expect(screen.queryByRole('textbox', { name: 'Standort' })).not.toBeInTheDocument()
    await user.click(mainAction())
    expect(onTakeIn).toHaveBeenCalledWith({ locationId: null, internalNote: null })
  })
})

describe('«Angaben fürs Lager» — what is typed (KAN-1263)', () => {
  it('hands over an Occasion\'s facts as the server takes them', async () => {
    const user = userEvent.setup()
    const onTakeIn = vi.fn()
    installFakeBackend([locationsRoute([])])
    renderWithProviders(<Step configuration={OCCASION} onTakeIn={onTakeIn} />)

    enterDate(screen.getByLabelText('Letzte MFK'), '2025-03-11')
    await user.type(screen.getByRole('textbox', { name: 'Vorbesitzer' }), '2')
    await user.click(screen.getByRole('checkbox', { name: 'Serviceheft lückenlos' }))
    await user.type(screen.getByRole('textbox', { name: 'Interne Bemerkung (freiwillig)' }), '  Kratzer Heckklappe ')
    await user.click(mainAction())

    expect(onTakeIn).toHaveBeenCalledWith({
      locationId: null,
      internalNote: 'Kratzer Heckklappe',
      usedCar: { lastMfkDate: '2025-03-11', previousOwnerCount: 2, serviceBookComplete: true },
    })
  })

  it('a date that cannot be read is refused at the field and nothing is taken in (KAN-1045)', async () => {
    const user = userEvent.setup()
    const onTakeIn = vi.fn()
    installFakeBackend([locationsRoute([])])
    renderWithProviders(<Step configuration={OCCASION} onTakeIn={onTakeIn} />)

    await user.type(screen.getByLabelText('Letzte MFK'), '31.02.2025')
    await user.click(mainAction())
    expect(screen.getByRole('alert')).toHaveTextContent(i18n.t('common.dateInput.invalid'))
    expect(screen.getByLabelText('Letzte MFK')).toHaveFocus()
    expect(onTakeIn).not.toHaveBeenCalled()
  })

  it('all of it is optional: an Occasion with nothing typed is taken in with nothing recorded', async () => {
    const user = userEvent.setup()
    const onTakeIn = vi.fn()
    installFakeBackend([locationsRoute([])])
    renderWithProviders(<Step configuration={OCCASION} onTakeIn={onTakeIn} />)

    await user.click(mainAction())
    expect(onTakeIn).toHaveBeenCalledWith({
      locationId: null,
      internalNote: null,
      usedCar: { lastMfkDate: null, previousOwnerCount: null, serviceBookComplete: null },
    })
  })

  it('«Serviceheft lückenlos» is true when ticked and «not known» otherwise, never «Nein» (answer 13)', async () => {
    const user = userEvent.setup()
    const onTakeIn = vi.fn()
    installFakeBackend([locationsRoute([])])
    renderWithProviders(<Step configuration={OCCASION} onTakeIn={onTakeIn} />)
    const book = screen.getByRole('checkbox', { name: 'Serviceheft lückenlos' })
    const sent = () => (onTakeIn.mock.calls[onTakeIn.mock.calls.length - 1][0] as IntakeFacts).usedCar?.serviceBookComplete

    expect(book).not.toBeChecked()
    await user.click(mainAction())
    expect(sent()).toBeNull()
    await user.click(book)
    await user.click(mainAction())
    expect(sent()).toBe(true)
    // Unticked again: nobody said the book has gaps.
    await user.click(book)
    await user.click(mainAction())
    expect(sent()).toBeNull()
    expect(onTakeIn.mock.calls.map(([facts]) => (facts as IntakeFacts).usedCar?.serviceBookComplete)).not.toContain(false)
  })

  it('a count that is no number is said in the bar and at the field, and nothing is handed over', async () => {
    const user = userEvent.setup()
    const onTakeIn = vi.fn()
    installFakeBackend([locationsRoute([])])
    renderWithProviders(<Step configuration={OCCASION} onTakeIn={onTakeIn} />)

    const owners = screen.getByRole('textbox', { name: 'Vorbesitzer' })
    await user.type(owners, 'zwei')
    expect(screen.getByText('Noch offen: Vorbesitzer als Zahl.')).toBeInTheDocument()
    expect(mainAction()).toBeEnabled()
    expect(mainAction()).toHaveAttribute('data-ready', 'false')

    await user.click(mainAction())
    expect(screen.getByRole('alert')).toHaveTextContent('Es fehlt noch: Vorbesitzer als Zahl.')
    expect(screen.getByText(i18n.t('stockDetail.usedCar.previousOwnersInvalid'))).toBeInTheDocument()
    expect(owners).toHaveFocus()
    expect(onTakeIn).not.toHaveBeenCalled()
  })

  it('an MFK in the future is said the same way', async () => {
    const user = userEvent.setup()
    const onTakeIn = vi.fn()
    installFakeBackend([locationsRoute([])])
    renderWithProviders(<Step configuration={OCCASION} onTakeIn={onTakeIn} />)

    enterDate(screen.getByLabelText('Letzte MFK'), '2999-01-01')
    expect(screen.getByText('Noch offen: MFK als Datum TT.MM.JJJJ, nicht in der Zukunft.')).toBeInTheDocument()
    await user.click(mainAction())
    expect(screen.getByText(i18n.t('apiRefusal.reasons.last_mfk_date_in_future'))).toBeInTheDocument()
    expect(onTakeIn).not.toHaveBeenCalled()
  })
})

// -- The whole take-in, from the Stock list's button ---------------------------------------------

function LocationProbe() {
  return <div data-testid="path">{useLocation().pathname}</div>
}

function installTakeIn(createStockItem: FakeRoute['handler'], locations: unknown[] = [HAUPTSITZ]) {
  let version = 1
  const saved = (req: { body: unknown }) =>
    configurationRead({
      id: 'cfg-1', mode: (req.body as { mode: 'build' | 'record' }).mode, source: 'manual', catalogueVariantId: null,
      brandDisplayName: 'Subaru', modelGroupName: 'Justy', variantName: 'G3X', mileageKm: 148000, version: (version += 1),
    })
  return installFakeBackend([
    { method: 'POST', match: /^\/configurations$/, handler: (req) => ({ __status: 201, body: saved(req) }) },
    { method: 'PATCH', match: /^\/configurations\/cfg-1(\/options)?$/, handler: (req) => saved({ body: { mode: 'record', ...(req.body as object) } }) },
    { method: 'POST', match: /^\/inventory\/stock-items$/, handler: createStockItem },
    locationsRoute(locations),
    { method: 'GET', match: /\/catalogue\/brands$/, handler: () => ({ items: [], state: 'ok' }) },
    { method: 'GET', match: /\/catalogue\/model-groups$/, handler: () => ({ items: [], state: 'ok' }) },
    { method: 'GET', match: /\/catalogue\/facets$/, handler: () => ({ browseAvailable: true, state: 'ok', coded: {}, numeric: {} }) },
    {
      method: 'GET',
      match: /\/catalogue\/variants$/,
      handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false, browseAvailable: true, state: 'ok' }),
    },
    ...CODED_REFERENCE_ROUTES,
    { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
  ])
}

/** Opens the take-in, configures a car by hand and presses «Weiter»: the second step. */
async function toSecondStep(user: ReturnType<typeof userEvent.setup>, kind: 'Neuwagen' | 'Occasion') {
  renderWithProviders(
    <>
      <LocationProbe />
      <AddToPipelineButton />
    </>,
    { route: '/stock' },
  )
  await user.click(screen.getByRole('button', { name: i18n.t('stockList.newStockItem') }))
  const overlay = await screen.findByRole('dialog')
  if (kind === 'Occasion') await user.click(within(overlay).getByRole('button', { name: 'Occasion' }))
  await user.click(within(overlay).getByRole('button', { name: i18n.t('configurator.find.manual') }))
  expect(purchaseOrPublishing()).toEqual([])
  await pickCodedFields()
  // The configurator's save is «Weiter» here, never «Weiter zum Einkauf».
  await user.click(await within(overlay).findByRole('button', { name: 'Weiter' }))
  await within(overlay).findByRole('heading', { name: 'Angaben fürs Lager' })
  expect(purchaseOrPublishing()).toEqual([])
  return overlay
}

describe('«Fahrzeug aufnehmen» — the second step ends the take-in on the car\'s page (KAN-1263)', () => {
  it('«Ins Lager aufnehmen» creates the Occasion with its facts, and the user lands on the car\'s page', async () => {
    const user = userEvent.setup()
    const backend = installTakeIn(() => ({ __status: 201, body: { id: 'si-9', stockNumber: 'S-000099' } }))
    const overlay = await toSecondStep(user, 'Occasion')
    expect(backend.callsTo(/^\/inventory\/stock-items$/, 'POST')).toHaveLength(0)

    enterDate(within(overlay).getByLabelText('Letzte MFK'), '2025-03-11')
    await user.type(within(overlay).getByRole('textbox', { name: 'Vorbesitzer' }), '1')
    await user.click(within(overlay).getByRole('checkbox', { name: 'Serviceheft lückenlos' }))
    await user.type(within(overlay).getByRole('textbox', { name: 'Interne Bemerkung (freiwillig)' }), 'Kratzer Heckklappe')
    await user.click(within(overlay).getByRole('button', { name: 'Ins Lager aufnehmen' }))

    await waitFor(() => expect(screen.getByTestId('path')).toHaveTextContent('/stock/si-9'))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    const [create] = backend.callsTo(/^\/inventory\/stock-items$/, 'POST')
    expect(create.body).toEqual({
      condition: 'used',
      configurationId: 'cfg-1',
      firstRegistrationDate: null,
      odometerKm: 148000,
      locationId: 'loc-1',
      internalNote: 'Kratzer Heckklappe',
      lastMfkDate: '2025-03-11',
      previousOwnerCount: 1,
      serviceBookComplete: true,
    })
    expect(create.headers.get('Idempotency-Key')).toBeTruthy()
  })

  it('a Neuwagen is created without the used car\'s facts', async () => {
    const user = userEvent.setup()
    const backend = installTakeIn(() => ({ __status: 201, body: { id: 'si-10', stockNumber: 'S-000100' } }), [HAUPTSITZ, HALLE])
    const overlay = await toSecondStep(user, 'Neuwagen')

    await user.type(within(overlay).getByRole('textbox', { name: 'Interne Bemerkung (freiwillig)' }), 'Liefertermin KW 4')
    await user.click(within(overlay).getByRole('button', { name: 'Ins Lager aufnehmen' }))

    await waitFor(() => expect(screen.getByTestId('path')).toHaveTextContent('/stock/si-10'))
    expect(backend.callsTo(/^\/inventory\/stock-items$/, 'POST')[0].body).toEqual({
      condition: 'new',
      configurationId: 'cfg-1',
      firstRegistrationDate: null,
      odometerKm: 148000,
      locationId: null,
      internalNote: 'Liefertermin KW 4',
    })
  })

  it('a car the Betrieb already holds is said in amber with the way to that car, and nothing is created', async () => {
    const user = userEvent.setup()
    installTakeIn(() =>
      status(409, { error: { code: 'conflict', message: 'This VIN is already in stock as S-000313.', details: { reason: 'vin_already_in_stock', stockItemId: 'si-313', stockNumber: 'S-000313' } } }),
    )
    const overlay = await toSecondStep(user, 'Occasion')
    await user.click(within(overlay).getByRole('button', { name: 'Ins Lager aufnehmen' }))

    const held = await within(overlay).findByTestId('stock-intake-held')
    expect(held).toHaveTextContent('Schon im Lager als S-000313. Ein Fahrzeug wird nur einmal aufgenommen.')
    expect(screen.getByTestId('path')).toHaveTextContent('/stock')
    // Leaving for that car throws the take-in away: asked first, as the search's own link (ADR-401).
    await user.click(within(held).getByRole('link', { name: 'Im Lager zeigen' }))
    await user.click(await screen.findByRole('button', { name: i18n.t('common.discardQuestion.keep') }))
    expect(screen.getByTestId('path')).toHaveTextContent('/stock')
    expect(within(overlay).getByRole('heading', { name: 'Angaben fürs Lager' })).toBeInTheDocument()
    await user.click(within(held).getByRole('link', { name: 'Im Lager zeigen' }))
    await user.click(await screen.findByRole('button', { name: i18n.t('common.discardQuestion.discard') }))
    await waitFor(() => expect(screen.getByTestId('path')).toHaveTextContent('/stock/si-313'))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('another refusal is said in the UI language, and the step stays', async () => {
    const user = userEvent.setup()
    installTakeIn(() => status(422, { error: { code: 'unprocessable', message: 'x', details: { reason: 'last_mfk_date_in_future' } } }))
    const overlay = await toSecondStep(user, 'Occasion')
    await user.click(within(overlay).getByRole('button', { name: 'Ins Lager aufnehmen' }))

    expect(await within(overlay).findByText(i18n.t('apiRefusal.reasons.last_mfk_date_in_future'))).toBeInTheDocument()
    expect(within(overlay).getByRole('heading', { name: 'Angaben fürs Lager' })).toBeInTheDocument()
  })

  it('leaving the second step asks first: the configuration is saved, but the car is in no stock', async () => {
    const user = userEvent.setup()
    const backend = installTakeIn(() => ({ __status: 201, body: { id: 'si-9' } }))
    const overlay = await toSecondStep(user, 'Occasion')

    await user.click(within(overlay).getByRole('button', { name: i18n.t('common.cancel') }))
    await user.click(await screen.findByRole('button', { name: i18n.t('common.discardQuestion.keep') }))
    expect(within(overlay).getByRole('heading', { name: 'Angaben fürs Lager' })).toBeInTheDocument()

    await user.keyboard('{Escape}')
    await user.click(await screen.findByRole('button', { name: i18n.t('common.discardQuestion.discard') }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(backend.callsTo(/^\/inventory\/stock-items$/, 'POST')).toHaveLength(0)
    expect(screen.getByTestId('path')).toHaveTextContent('/stock')
  })

  it('«Zurück» returns to the configurator of the saved car and loses nothing typed here', async () => {
    const user = userEvent.setup()
    const backend = installTakeIn(() => ({ __status: 201, body: { id: 'si-9' } }))
    const overlay = await toSecondStep(user, 'Occasion')

    await user.type(within(overlay).getByRole('textbox', { name: 'Interne Bemerkung (freiwillig)' }), 'Kratzer Heckklappe')
    await user.click(within(overlay).getByRole('button', { name: 'Zurück' }))
    expect(within(overlay).queryByRole('heading', { name: 'Angaben fürs Lager' })).not.toBeInTheDocument()

    // The same configuration is corrected, never a second one created.
    await user.click(await within(overlay).findByRole('button', { name: 'Weiter' }))
    await within(overlay).findByRole('heading', { name: 'Angaben fürs Lager' })
    expect(backend.callsTo(/^\/configurations$/, 'POST')).toHaveLength(1)
    expect(backend.callsTo(/^\/configurations\/cfg-1$/, 'PATCH')).toHaveLength(1)
    expect(within(overlay).getByRole('textbox', { name: 'Interne Bemerkung (freiwillig)' })).toHaveValue('Kratzer Heckklappe')
  })

  // Review of KAN-1263 (ADR-401): «Weiter» saved the configuration, so the configurator itself has
  // nothing typed; the take-in still holds that configuration and what was typed in the second
  // step, and the car is in no stock. Every way out asks, in both steps — also after «Zurück».
  const asksAndStays = async (overlay: HTMLElement, stillThere: () => HTMLElement) => {
    await keepEditing()
    expect(screen.getByRole('dialog')).toBe(overlay)
    expect(stillThere()).toBeInTheDocument()
  }
  const keepEditing = async () => {
    const keep = await screen.findByRole('button', { name: i18n.t('common.discardQuestion.keep') })
    await userEvent.click(keep)
    await waitFor(() => expect(screen.queryByRole('button', { name: i18n.t('common.discardQuestion.keep') })).not.toBeInTheDocument())
  }
  const closeButton = () => screen.getByRole('button', { name: i18n.t('common.overlay.close') })

  it('after «Zurück», Escape asks before it throws the take-in away', async () => {
    const user = userEvent.setup()
    installTakeIn(() => ({ __status: 201, body: { id: 'si-9' } }))
    const overlay = await toSecondStep(user, 'Occasion')
    await user.type(within(overlay).getByRole('textbox', { name: 'Interne Bemerkung (freiwillig)' }), 'Kratzer Heckklappe')
    await user.click(within(overlay).getByRole('button', { name: 'Zurück' }))
    const next = await within(overlay).findByRole('button', { name: 'Weiter' })

    next.focus()
    await user.keyboard('{Escape}')
    await asksAndStays(overlay, () => within(overlay).getByRole('button', { name: 'Weiter' }))

    // Nothing typed in the second step is lost by having been asked.
    await user.click(within(overlay).getByRole('button', { name: 'Weiter' }))
    expect(await within(overlay).findByRole('textbox', { name: 'Interne Bemerkung (freiwillig)' })).toHaveValue('Kratzer Heckklappe')
  })

  it('after «Zurück», «Abbrechen» asks; «Verwerfen» then closes the take-in', async () => {
    const user = userEvent.setup()
    const backend = installTakeIn(() => ({ __status: 201, body: { id: 'si-9' } }))
    const overlay = await toSecondStep(user, 'Occasion')
    await user.click(within(overlay).getByRole('button', { name: 'Zurück' }))
    await within(overlay).findByRole('button', { name: 'Weiter' })

    await user.click(within(overlay).getByRole('button', { name: i18n.t('common.cancel') }))
    await asksAndStays(overlay, () => within(overlay).getByRole('button', { name: 'Weiter' }))

    await user.click(within(overlay).getByRole('button', { name: i18n.t('common.cancel') }))
    await user.click(await screen.findByRole('button', { name: i18n.t('common.discardQuestion.discard') }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(backend.callsTo(/^\/inventory\/stock-items$/, 'POST')).toHaveLength(0)
  })

  // KAN-1296 (Anto, 24.12.2026): «Zurück zur Auswahl» leads to another car, and what was typed here
  // was typed for this one. Typed → asked; nothing typed → back at once, saved configuration or not.
  it('«Zurück zur Auswahl» asks about what was typed in the second step; «Verwerfen» forgets it', async () => {
    const user = userEvent.setup()
    installTakeIn(() => ({ __status: 201, body: { id: 'si-9' } }))
    const overlay = await toSecondStep(user, 'Occasion')
    await user.type(within(overlay).getByRole('textbox', { name: 'Interne Bemerkung (freiwillig)' }), 'Kratzer Heckklappe')
    await user.click(within(overlay).getByRole('button', { name: 'Zurück' }))

    const toSelection = () => within(overlay).findByRole('button', { name: i18n.t('configurator.configure.back') })
    const discard = () => screen.findByRole('button', { name: i18n.t('common.discardQuestion.discard') })
    const manual = () => within(overlay).findByRole('button', { name: i18n.t('configurator.find.manual') })
    await user.click(await toSelection())
    await asksAndStays(overlay, () => within(overlay).getByRole('button', { name: 'Weiter' }))
    await user.click(await toSelection())
    await user.click(await discard())
    await user.click(await manual())

    // Forgotten: the next car's configurator has nothing typed, so going back asks nothing.
    await user.click(await toSelection())
    expect(screen.queryByRole('button', { name: i18n.t('common.discardQuestion.discard') })).not.toBeInTheDocument()
    expect(await manual()).toBeInTheDocument()
  })

  it('the layer\'s ✕ asks in the second step, and after «Zurück»', async () => {
    const user = userEvent.setup()
    installTakeIn(() => ({ __status: 201, body: { id: 'si-9' } }))
    const overlay = await toSecondStep(user, 'Neuwagen')

    await user.click(closeButton())
    await asksAndStays(overlay, () => within(overlay).getByRole('heading', { name: 'Angaben fürs Lager' }))

    await user.click(within(overlay).getByRole('button', { name: 'Zurück' }))
    await within(overlay).findByRole('button', { name: 'Weiter' })
    await user.click(closeButton())
    await asksAndStays(overlay, () => within(overlay).getByRole('button', { name: 'Weiter' }))

    // Back in the second step the one guard still answers (it was never the step's own).
    await user.click(within(overlay).getByRole('button', { name: 'Weiter' }))
    await within(overlay).findByRole('heading', { name: 'Angaben fürs Lager' })
    await user.keyboard('{Escape}')
    await asksAndStays(overlay, () => within(overlay).getByRole('heading', { name: 'Angaben fürs Lager' }))
  })
})
