// @vitest-environment jsdom
import { afterEach, beforeAll, describe, expect, it } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, type FakeRoute } from '../../../../test/fakeBackend'
import type { AreaSettingsRead, SettingChangeRead, SettingDeclarationRead, SettingSlotRead } from '../../../../api/types'
import { SettingRows } from './SettingRows'
import { useSettingArea } from './useSettings'

// KAN-805 PR-5 — the settings store's rows with their query, as «Grundwerte» and «Teile» show
// them (the generic screen these tests were written against is gone: D-A-48, KAN-910): reading,
// editing, history and restore, and the three things KAN-805's Design section asks to make visible: «not set» as a
// state of its own, a location's inherited value marked as such, the history
// with who, when, before and after (a restore adds an entry).

const ME = (canWrite: boolean): FakeRoute => ({
  method: 'GET',
  match: /\/auth\/me$/,
  handler: () => ({
    user: { id: 'user-1', firstName: 'Anna', lastName: 'Muster', email: 'anna@example.ch' },
    activeDealership: { id: 'd-1', legalName: 'Garage Muster AG' },
    memberships: [{ id: 'd-1', legalName: 'Garage Muster AG' }],
    entitlements: ALL_ENTITLEMENTS,
    writableCapabilities: canWrite ? ALL_GATED_CAPABILITIES : [],
    isActiveDealershipManager: canWrite,
  }),
})

const declaration = (overrides: Partial<SettingDeclarationRead>): SettingDeclarationRead => ({
  key: 'testarea.x',
  area: 'testarea',
  module: 'aftersales',
  kind: 'number',
  whenNotSet: 'quiet',
  actsAs: null,
  minimum: null,
  maximum: null,
  decimals: 0,
  unit: null,
  choices: [],
  checklistItem: false,
  checklistBlocks: null,
  choiceRequires: [],
  divides: null,
  multipleOf: null,
  ...overrides,
})

const slot = (overrides: Partial<SettingSlotRead> = {}): SettingSlotRead => ({
  locationId: null,
  isSet: false,
  value: null,
  version: 0,
  changedAt: null,
  changedBy: null,
  fitsDeclaration: true,
  ...overrides,
})

const WAIT = declaration({ key: 'testarea.wait_minutes', unit: 'minutes', checklistItem: true })
const SWITCH = declaration({ key: 'testarea.typed_with_vat', kind: 'switch', whenNotSet: 'refuses' })
const UNIT = declaration({
  key: 'testarea.time_unit',
  kind: 'choice',
  whenNotSet: 'acts_as',
  actsAs: { choice: 'hours' },
  choices: ['hours', 'work_units'],
})
const FEE = declaration({ key: 'testarea.small_parts_fee', kind: 'amount' })
const SURCHARGE = declaration({ key: 'testarea.surcharge', kind: 'amount' })
const NOTE = declaration({ key: 'testarea.desk_note', module: null, kind: 'text' })

const AREA: AreaSettingsRead = {
  area: 'testarea',
  showsLocations: true,
  locations: [
    { id: 'loc-seat', name: 'Hauptsitz', isActive: true },
    { id: 'loc-nord', name: 'Nord', isActive: true },
  ],
  settings: [
    {
      declaration: WAIT,
      dealership: slot({ isSet: true, value: { number: '15' }, version: 1 }),
      locations: [slot({ locationId: 'loc-nord', isSet: true, value: { number: '30' }, version: 1 })],
    },
    { declaration: SWITCH, dealership: slot(), locations: [] },
    {
      declaration: UNIT,
      dealership: slot(),
      locations: [slot({ locationId: 'loc-nord', isSet: true, value: { choice: 'work_units' }, version: 3 })],
    },
    { declaration: FEE, dealership: slot({ version: 2, fitsDeclaration: false }), locations: [] },
    { declaration: SURCHARGE, dealership: slot({ isSet: true, value: { number: '12.50' }, version: 5 }), locations: [] },
    { declaration: NOTE, dealership: slot({ isSet: true, value: { text: { name: 'Bitte klingeln', translations: {} } }, version: 3 }), locations: [] },
  ],
}

const change = (overrides: Partial<SettingChangeRead>): SettingChangeRead => ({
  id: 'c-x',
  key: WAIT.key,
  locationId: null,
  origin: 'edit',
  isSet: true,
  value: { number: '15' },
  versionAfter: 1,
  restoredFromId: null,
  createdAt: '2026-11-25T08:00:00Z',
  createdBy: 'user-2',
  createdByName: 'Beat Keller',
  isSetBefore: false,
  valueBefore: null,
  ...overrides,
})

beforeAll(() => {
  const add = (key: string, value: string) => i18n.addResource('de', 'translation', `settings.${key}`, value)
  add('units.minutes', 'Minuten')
  add('keys.testarea.wait_minutes.label', 'Wartezeit')
  add('keys.testarea.typed_with_vat.label', 'Preise inkl. MWST erfasst')
  add('keys.testarea.time_unit.label', 'Zeiteinheit')
  add('keys.testarea.time_unit.options.hours', 'Stunden')
  add('keys.testarea.time_unit.options.work_units', 'Arbeitswerte')
  add('keys.testarea.small_parts_fee.label', 'Kleinteilepauschale')
  add('keys.testarea.desk_note.label', 'Hinweis am Empfang')
  add('keys.testarea.surcharge.label', 'Zuschlag')
  add('keys.testarea.vat_rate.label', 'MWST-Satz')
})

afterEach(() => cleanup())

/** An area and its rows, wired as the screens do it. */
function Area() {
  const area = useSettingArea('d-1', 'testarea')
  return area.data ? <SettingRows dealershipId="d-1" data={area.data} onReload={() => void area.refetch()} /> : null
}

function renderArea(routes: FakeRoute[], canWrite = true) {
  const backend = installFakeBackend([
    ME(canWrite),
    { method: 'GET', match: /\/dealerships\/d-1\/setting-areas\/testarea$/, handler: () => AREA },
    ...routes,
  ])
  renderWithProviders(<Area />)
  return backend
}

const rowOf = async (label: string) => {
  const table = within(await screen.findByRole('table', { name: 'Einstellungen' }))
  return within(table.getByText(label).closest('tr') as HTMLElement)
}

// A setting's cell by column: Betrieb, then Hauptsitz, then Nord.
const COLUMNS = { Betrieb: 1, Hauptsitz: 2, Nord: 3 } as const
const cellOf = async (label: string, column: keyof typeof COLUMNS) => {
  const table = within(await screen.findByRole('table', { name: 'Einstellungen' }))
  const row = table.getByText(label).closest('tr') as HTMLElement
  return within(row.querySelectorAll('td')[COLUMNS[column]] as HTMLElement)
}

describe('SettingRows: reading, editing, history (KAN-805)', () => {
  it('shows «not set» as a state of its own, with what it does', async () => {
    renderArea([])
    const unit = await cellOf('Zeiteinheit', 'Betrieb')
    // A badge of its own (Anto, 2026-11-25; ADR-220), never the empty-field italic.
    const notSet = unit.getByText('Nicht angegeben')
    expect(notSet.style.border).not.toBe('') // the kit Badge's outline
    expect(notSet.style.fontStyle).not.toBe('italic')
    expect(unit.getByText('Ohne Wert gilt: Stunden')).toBeInTheDocument()
    const vat = await rowOf('Preise inkl. MWST erfasst')
    expect(vat.getByText('Ohne Wert wird abgelehnt, was diese Einstellung braucht.')).toBeInTheDocument()
    // Never «off» or zero for a switch that is not set.
    expect(vat.queryByText('Aus')).toBeNull()
    const fee = await rowOf('Kleinteilepauschale')
    expect(fee.getByText('Gespeicherter Wert passt nicht mehr – gilt als nicht angegeben')).toBeInTheDocument()
  })

  it('shows a location without a value of its own with the Betrieb’s value, marked as inherited', async () => {
    renderArea([])
    const own = await cellOf('Wartezeit', 'Betrieb')
    expect(own.getByText('15 Minuten')).toBeInTheDocument()
    expect(own.queryByText('vom Betrieb')).toBeNull()
    const inheriting = await cellOf('Wartezeit', 'Hauptsitz')
    expect(inheriting.getByText('15 Minuten')).toBeInTheDocument() // the value in force there, readable
    expect(inheriting.getByText('vom Betrieb')).toBeInTheDocument() // marked as inherited
    const nord = await cellOf('Wartezeit', 'Nord')
    expect(nord.getByText('30 Minuten')).toBeInTheDocument()
    expect(nord.queryByText('vom Betrieb')).toBeNull()
    for (const column of ['Hauptsitz', 'Nord'] as const) {
      const vat = await cellOf('Preise inkl. MWST erfasst', column)
      expect(vat.getByText('Nicht angegeben')).toBeInTheDocument()
      expect(vat.getByText('vom Betrieb')).toBeInTheDocument()
    }
    expect((await rowOf('Wartezeit')).getByText('Einrichtung')).toBeInTheDocument() // a setup-checklist item
  })

  it('the manager edits a value inline under If-Match on its slot', async () => {
    const backend = renderArea([
      {
        method: 'PUT',
        match: /\/dealerships\/d-1\/setting-values\/testarea\.wait_minutes$/,
        handler: () => slot({ isSet: true, value: { number: '20' }, version: 2 }),
      },
    ])
    const user = userEvent.setup()
    await user.click((await cellOf('Wartezeit', 'Betrieb')).getByText('15 Minuten'))
    const input = await screen.findByRole('textbox', { name: 'Wartezeit · Betrieb' })
    await user.clear(input)
    await user.type(input, '20{Enter}')
    await waitFor(() => expect(backend.callsTo(/setting-values\/testarea\.wait_minutes$/, 'PUT')).toHaveLength(1))
    const call = backend.callsTo(/setting-values\/testarea\.wait_minutes$/, 'PUT')[0]
    expect(call.body).toEqual({ value: { number: '20' } })
    expect(call.headers.get('If-Match')).toBe('1')
  })

  it('a location takes the Betrieb’s value again by clearing its own', async () => {
    const backend = renderArea([
      {
        method: 'PUT',
        match: /\/setting-values\/testarea\.time_unit\/locations\/loc-nord$/,
        handler: () => slot({ locationId: 'loc-nord' }),
      },
    ])
    const user = userEvent.setup()
    expect((await cellOf('Zeiteinheit', 'Hauptsitz')).getByText('vom Betrieb')).toBeInTheDocument()
    // Nord's own, version 3 (the Betrieb's slot is at 0).
    await user.click((await cellOf('Zeiteinheit', 'Nord')).getByText('Arbeitswerte'))
    await user.click(await screen.findByRole('option', { name: 'Wert des Betriebs übernehmen' }))
    await waitFor(() => expect(backend.callsTo(/time_unit\/locations\/loc-nord$/, 'PUT')).toHaveLength(1))
    const call = backend.callsTo(/time_unit\/locations\/loc-nord$/, 'PUT')[0]
    expect(call.body).toEqual({ value: null })
    expect(call.headers.get('If-Match')).toBe('3')
  })

  it('a text is edited in a dialog: the name, and a translation only where one is given', async () => {
    const backend = renderArea([
      {
        method: 'PUT',
        match: /\/setting-values\/testarea\.desk_note$/,
        handler: () => slot({ isSet: true, value: { text: { name: 'Bitte läuten', translations: { fr: 'Sonnez svp' } } }, version: 4 }),
      },
    ])
    const user = userEvent.setup()
    const note = await rowOf('Hinweis am Empfang')
    expect((await cellOf('Hinweis am Empfang', 'Betrieb')).getByText('Bitte klingeln')).toBeInTheDocument()
    await user.click(note.getByRole('button', { name: 'Bearbeiten: Hinweis am Empfang · Betrieb' }))
    const dialog = within(await screen.findByRole('dialog'))
    const name = dialog.getByRole('textbox', { name: /^Text/ })
    await user.clear(name)
    await user.type(name, 'Bitte läuten')
    await user.type(dialog.getByRole('textbox', { name: 'Français' }), 'Sonnez svp')
    await user.click(dialog.getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(backend.callsTo(/desk_note$/, 'PUT')).toHaveLength(1))
    const call = backend.callsTo(/desk_note$/, 'PUT')[0]
    expect(call.body).toEqual({ value: { text: { name: 'Bitte läuten', translations: { fr: 'Sonnez svp' } } } })
    expect(call.headers.get('If-Match')).toBe('3')
  })

  // KAN-847 — the save is never held back: an emptied name says so and nothing is sent.
  it('a text emptied of its name says so on save and sends nothing', async () => {
    const backend = renderArea([])
    const user = userEvent.setup()
    const note = await rowOf('Hinweis am Empfang')
    await user.click(note.getByRole('button', { name: 'Bearbeiten: Hinweis am Empfang · Betrieb' }))
    const dialog = within(await screen.findByRole('dialog'))
    await user.clear(dialog.getByRole('textbox', { name: /^Text/ }))
    const save = dialog.getByRole('button', { name: 'Speichern' })
    expect(save).toBeEnabled()
    await user.click(save)
    expect(await dialog.findByText(i18n.t('settings.text.missing.name'))).toBeInTheDocument()
    expect(backend.callsTo(/desk_note$/, 'PUT')).toHaveLength(0)
  })

  it('the history shows who, when, before and after, and a restore adds an entry', async () => {
    const backend = renderArea([
      {
        method: 'GET',
        match: /\/setting-values\/testarea\.wait_minutes\/history/,
        handler: () => ({
          items: [
            change({ id: 'c-2', value: { number: '15' }, versionAfter: 2, createdBy: 'user-1', createdByName: 'Anna Muster', isSetBefore: true, valueBefore: { number: '10' } }),
            change({ id: 'c-1', value: { number: '10' }, versionAfter: 1 }),
            change({ id: 'c-0', value: { number: '15' }, versionAfter: 0 }),
          ],
          nextCursor: null,
        }),
      },
      {
        method: 'POST',
        match: /\/setting-changes\/c-1\/restore$/,
        handler: () => slot({ isSet: true, value: { number: '10' }, version: 2 }),
      },
    ])
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Verlauf: Wartezeit' }))
    const history = within(await screen.findByRole('list', { name: 'Verlauf' }))
    const entries = history.getAllByRole('listitem')
    expect(within(entries[0]).getByText('Sie')).toBeInTheDocument()
    expect(within(entries[0]).getByText('10 Minuten → 15 Minuten')).toBeInTheDocument()
    expect(within(entries[0]).getByText('Aktuell')).toBeInTheDocument()
    expect(within(entries[1]).getByText('Beat Keller')).toBeInTheDocument()
    expect(within(entries[1]).getByText('Nicht angegeben → 10 Minuten')).toBeInTheDocument()
    // The current value is not offered for restore, nor an earlier entry
    // holding the same value (it would add nothing); a different one is.
    expect(within(entries[0]).queryByRole('button', { name: /wiederherstellen/ })).toBeNull()
    expect(within(entries[2]).queryByRole('button', { name: /wiederherstellen/ })).toBeNull()
    await user.click(within(entries[1]).getByRole('button', { name: '«10 Minuten» wiederherstellen' }))
    await waitFor(() => expect(backend.callsTo(/setting-changes\/c-1\/restore$/, 'POST')).toHaveLength(1))
    expect(backend.callsTo(/setting-changes\/c-1\/restore$/, 'POST')[0].headers.get('If-Match')).toBe('1')
  })

  it('a location’s history restores under that location’s own version', async () => {
    const backend = renderArea([
      {
        method: 'GET',
        match: /\/setting-values\/testarea\.time_unit\/history/,
        handler: (req) =>
          req.params.get('locationId') === 'loc-nord'
            ? {
                items: [
                  change({ id: 'n-2', key: UNIT.key, locationId: 'loc-nord', value: { choice: 'work_units' }, versionAfter: 3 }),
                  change({ id: 'n-1', key: UNIT.key, locationId: 'loc-nord', value: { choice: 'hours' }, versionAfter: 2 }),
                ],
                nextCursor: null,
              }
            : { items: [], nextCursor: null },
      },
      { method: 'POST', match: /\/setting-changes\/n-1\/restore$/, handler: () => slot({ locationId: 'loc-nord', version: 4 }) },
    ])
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Verlauf: Zeiteinheit' }))
    expect(await screen.findByText('Noch keine Änderung')).toBeInTheDocument() // the Betrieb's own slot
    await user.click(screen.getByRole('radio', { name: 'Nord' }))
    const history = within(await screen.findByRole('list', { name: 'Verlauf' }))
    await user.click(history.getByRole('button', { name: '«Stunden» wiederherstellen' }))
    await waitFor(() => expect(backend.callsTo(/setting-changes\/n-1\/restore$/, 'POST')).toHaveLength(1))
    expect(backend.callsTo(/setting-changes\/n-1\/restore$/, 'POST')[0].headers.get('If-Match')).toBe('3')
  })

  it('an amount is typed through the kit’s CHF editor', async () => {
    const backend = renderArea([
      { method: 'PUT', match: /\/setting-values\/testarea\.surcharge$/, handler: () => slot({ isSet: true, value: { number: '15' }, version: 6 }) },
    ])
    const user = userEvent.setup()
    await user.click((await cellOf('Zuschlag', 'Betrieb')).getByText('CHF 12.50'))
    const input = await screen.findByRole('textbox', { name: 'Zuschlag · Betrieb' })
    expect(input).toHaveValue("CHF 12.5") // the kit's editor drops the fixed decimals while editing
    await user.clear(input)
    await user.type(input, '15{Enter}')
    await waitFor(() => expect(backend.callsTo(/surcharge$/, 'PUT')).toHaveLength(1))
    expect(backend.callsTo(/surcharge$/, 'PUT')[0].body).toEqual({ value: { number: '15' } })
  })

  it('a click and blur on a value that no longer fits writes nothing', async () => {
    const backend = renderArea([])
    const user = userEvent.setup()
    await user.click((await cellOf('Kleinteilepauschale', 'Betrieb')).getByText('Nicht angegeben'))
    await screen.findByRole('textbox', { name: 'Kleinteilepauschale · Betrieb' })
    await user.click(document.body)
    await user.keyboard('{Tab}')
    await new Promise((resolve) => setTimeout(resolve, 50))
    expect(backend.callsTo(/small_parts_fee/, 'PUT')).toHaveLength(0)
  })

  it('a stored value that no longer fits is removed by its own button', async () => {
    const backend = renderArea([
      { method: 'PUT', match: /\/setting-values\/testarea\.small_parts_fee$/, handler: () => slot({ version: 3 }) },
    ])
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Gespeicherten Wert entfernen' }))
    await waitFor(() => expect(backend.callsTo(/small_parts_fee$/, 'PUT')).toHaveLength(1))
    const call = backend.callsTo(/small_parts_fee$/, 'PUT')[0]
    expect(call.body).toEqual({ value: null })
    expect(call.headers.get('If-Match')).toBe('2')
  })

  it('choosing «Nicht angegeben» clears a stale choice (never mistaken for an untouched blur)', async () => {
    const staleUnit: AreaSettingsRead = {
      ...AREA,
      settings: AREA.settings.map((setting) =>
        setting.declaration.key === UNIT.key ? { ...setting, dealership: slot({ version: 4, fitsDeclaration: false }) } : setting,
      ),
    }
    const backend = installFakeBackend([
      ME(true),
      { method: 'GET', match: /\/dealerships\/d-1\/setting-areas\/testarea$/, handler: () => staleUnit },
      { method: 'PUT', match: /\/setting-values\/testarea\.time_unit$/, handler: () => slot({ version: 5 }) },
    ])
    renderWithProviders(<Area />)
    const user = userEvent.setup()
    await user.click((await cellOf('Zeiteinheit', 'Betrieb')).getByText('Nicht angegeben'))
    await user.click(await screen.findByRole('option', { name: 'Nicht angegeben' }))
    await waitFor(() => expect(backend.callsTo(/time_unit$/, 'PUT')).toHaveLength(1))
    const call = backend.callsTo(/time_unit$/, 'PUT')[0]
    expect(call.body).toEqual({ value: null })
    expect(call.headers.get('If-Match')).toBe('4')
  })

  it('over a stale value, restoring an earlier «not set» is offered', async () => {
    renderArea([
      {
        method: 'GET',
        match: /\/setting-values\/testarea\.small_parts_fee\/history/,
        handler: () => ({
          items: [
            change({ id: 'f-2', key: FEE.key, value: { number: '200' }, versionAfter: 2, isSetBefore: false }),
            change({ id: 'f-1', key: FEE.key, isSet: false, value: null, versionAfter: 1 }),
          ],
          nextCursor: null,
        }),
      },
    ])
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Verlauf: Kleinteilepauschale' }))
    const history = within(await screen.findByRole('list', { name: 'Verlauf' }))
    expect(history.getByRole('button', { name: '«Nicht angegeben» wiederherstellen' })).toBeInTheDocument()
  })

  it('with one location and no location value, no location column is shown (criterion 6)', async () => {
    const single: AreaSettingsRead = { ...AREA, showsLocations: false }
    installFakeBackend([
      ME(true),
      { method: 'GET', match: /\/dealerships\/d-1\/setting-areas\/testarea$/, handler: () => single },
      { method: 'GET', match: /\/setting-values\/testarea\.wait_minutes\/history/, handler: () => ({ items: [], nextCursor: null }) },
    ])
    renderWithProviders(<Area />)
    const table = within(await screen.findByRole('table', { name: 'Einstellungen' }))
    expect(table.queryByRole('columnheader', { name: 'Hauptsitz' })).toBeNull()
    expect(table.queryByRole('columnheader', { name: 'Nord' })).toBeNull()
    const user = userEvent.setup()
    await user.click(table.getByRole('button', { name: 'Verlauf: Wartezeit' }))
    await screen.findByText('Noch keine Änderung')
    expect(screen.queryByRole('radio', { name: 'Nord' })).toBeNull() // no location scope either
  })

  it('every other role reads the values and the history, and changes nothing', async () => {
    renderArea(
      [
        {
          method: 'GET',
          match: /\/setting-values\/testarea\.wait_minutes\/history/,
          handler: () => ({ items: [change({ id: 'c-2', versionAfter: 2 }), change({ id: 'c-1' })], nextCursor: null }),
        },
      ],
      false,
    )
    const user = userEvent.setup()
    await user.click((await cellOf('Wartezeit', 'Betrieb')).getByText('15 Minuten'))
    expect(screen.queryByRole('textbox', { name: 'Wartezeit · Betrieb' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Gespeicherten Wert entfernen' })).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Verlauf: Wartezeit' }))
    const history = within(await screen.findByRole('list', { name: 'Verlauf' }))
    expect(history.getAllByRole('listitem')).toHaveLength(2)
    expect(history.queryByRole('button', { name: /wiederherstellen/ })).toBeNull()
  })
})

// KAN-1712: a whole-number setting dropped the point, so «0.5» was saved as 5; and a lone «-» was taken out
// as the cell was left, which cleared the setting. Typed key by key, as the fault came up while typing.
describe('SettingRows: a number is judged as typed (KAN-1712)', () => {
  const VAT = declaration({ key: 'testarea.vat_rate', decimals: 2 })
  const PUT = /\/setting-values\/testarea\./
  const LEAVE = ['Enter', 'a click elsewhere', 'Tab'] as const

  async function edit(key: 'wait_minutes' | 'vat_rate' | 'surcharge') {
    const minimum = declaration({ ...WAIT, minimum: '5', maximum: '60' })
    const area: AreaSettingsRead = {
      ...AREA,
      settings: [
        { declaration: minimum, dealership: slot({ isSet: true, value: { number: '15' }, version: 1 }), locations: [] },
        { declaration: VAT, dealership: slot({ isSet: true, value: { number: '8.1' }, version: 1 }), locations: [] },
        { declaration: SURCHARGE, dealership: slot({ isSet: true, value: { number: '12.50' }, version: 5 }), locations: [] },
      ],
    }
    const backend = installFakeBackend([
      ME(true),
      { method: 'GET', match: /\/dealerships\/d-1\/setting-areas\/testarea$/, handler: () => area },
      { method: 'PUT', match: PUT, handler: () => slot({ isSet: true, value: { number: '20' }, version: 2 }) },
    ])
    renderWithProviders(
      <>
        <Area />
        <button type="button">daneben</button>
      </>,
    )
    const user = userEvent.setup()
    const [label, shown] = { wait_minutes: ['Wartezeit', '15 Minuten'], vat_rate: ['MWST-Satz', '8.10'], surcharge: ['Zuschlag', 'CHF 12.50'] }[key]
    await user.click((await cellOf(label, 'Betrieb')).getByText(shown))
    const input = (await screen.findByRole('textbox', { name: `${label} · Betrieb` })) as HTMLInputElement
    await user.clear(input)
    const leave = async (how: (typeof LEAVE)[number]) => {
      if (how === 'Enter') await user.keyboard('{Enter}')
      else if (how === 'Tab') await user.tab()
      else await user.click(screen.getByRole('button', { name: 'daneben' }))
    }
    return { user, input, leave, sent: () => backend.callsTo(PUT, 'PUT').map((call) => call.body) }
  }

  // «0.5» is below the setting's 5 as well, and the bounds are what the field says first (KAN-1714).
  const FRACTIONS = [
    ['0.5', ['0', '0.', '0.5'], 'Muss zwischen 5 und 60 liegen'],
    ['12.5', ['1', '12', '12.', '12.5'], 'Nur ganze Zahlen'],
  ] as const
  it.each(FRACTIONS.flatMap((fraction) => LEAVE.map((how) => [...fraction, how] as const)))(
    'a whole-number setting shows «%s» as typed (%j) and refuses it at the cell, «%s» (%s)',
    async (typed, stages, sentence, how) => {
      const { user, input, leave, sent } = await edit('wait_minutes')
      const shown: string[] = []
      for (const key of typed) {
        await user.keyboard(key)
        shown.push(input.value)
      }
      expect(shown).toEqual(stages)
      await leave(how)
      expect(await screen.findByText(sentence)).toBeInTheDocument()
      expect(screen.getByRole('textbox', { name: 'Wartezeit · Betrieb' })).toHaveValue(typed)
      expect(sent()).toEqual([])
    },
  )

  it.each((['-', '.'] as const).flatMap((typed) => LEAVE.map((how) => [typed, how] as const)))(
    'a lone «%s» is refused at the cell, and does not clear the setting (%s)',
    async (typed, how) => {
      const { user, leave, sent } = await edit('wait_minutes')
      await user.keyboard(typed)
      await leave(how)
      expect(await screen.findByText('Noch keine gültige Zahl')).toBeInTheDocument()
      await waitFor(() => expect(screen.getByRole('textbox', { name: 'Wartezeit · Betrieb' })).toHaveValue(typed))
      expect(sent()).toEqual([])
    },
  )

  it('the figure typed next is saved, and the sentence goes', async () => {
    const { user, input, leave, sent } = await edit('wait_minutes')
    await user.keyboard('12,5')
    await leave('a click elsewhere')
    await screen.findByText('Nur ganze Zahlen')
    await user.click(input)
    await user.clear(input)
    await user.keyboard('20')
    expect(screen.queryByText('Nur ganze Zahlen')).toBeNull()
    await user.keyboard('{Enter}')
    await waitFor(() => expect(sent()).toEqual([{ value: { number: '20' } }]))
  })

  it('Escape ends the edit with the value it had', async () => {
    const { user, leave, sent } = await edit('wait_minutes')
    await user.keyboard('0.5')
    await leave('Enter')
    await user.keyboard('{Escape}')
    expect((await cellOf('Wartezeit', 'Betrieb')).getByText('15 Minuten')).toBeInTheDocument()
    expect(sent()).toEqual([])
  })

  // KAN-1714: the cell names the bounds itself; before, the server refused it (KAN-1712).
  it.each(LEAVE)('a figure below the bound is refused at the cell, never moved to the bound without a word (%s)', async (how) => {
    const { user, input, leave, sent } = await edit('wait_minutes')
    await user.keyboard('3')
    await leave(how)
    expect(await screen.findByText('Muss zwischen 5 und 60 liegen')).toBeInTheDocument()
    expect(input).toHaveValue('3')
    expect(sent()).toEqual([])
  })

  it('an emptied number still clears the setting', async () => {
    const { leave, sent } = await edit('wait_minutes')
    await leave('Enter')
    await waitFor(() => expect(sent()).toEqual([{ value: null }]))
  })

  it('a setting with decimals takes «0,5»', async () => {
    const { user, leave, sent } = await edit('vat_rate')
    await user.keyboard('0,5')
    await leave('Enter')
    await waitFor(() => expect(sent()).toEqual([{ value: { number: '0.5' } }]))
  })

  it.each(LEAVE)('a lone «-» in an amount is refused as well (%s)', async (how) => {
    const { user, leave, sent } = await edit('surcharge')
    await user.keyboard('-')
    await leave(how)
    expect(await screen.findByText('Noch keine gültige Zahl')).toBeInTheDocument()
    expect(sent()).toEqual([])
  })
})
