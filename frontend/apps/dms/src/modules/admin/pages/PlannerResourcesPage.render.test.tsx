// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { beginningsLost, keyByKey } from '../../../test/keyByKey'
import { renderWithProviders } from '../../../test/renderWithProviders'
import {
  ALL_ENTITLEMENTS,
  ALL_GATED_CAPABILITIES,
  installFakeBackend,
  status,
  type FakeRoute,
  type RecordedCall,
} from '../../../test/fakeBackend'
import { refusalReasonKey } from '../../../shared/apiRefusal'
import { PlannerResourcesPage } from './PlannerResourcesPage'

// KAN-808 PR-2 — Dealer Administration › Planner resources (S7).

const BASE = /^\/dealerships\/dealership-1/
const PLANNING = `${BASE.source}/planning`

const entry = (id: string, name: string, extra: Record<string, unknown> = {}) => ({
  id,
  name,
  nameTranslations: {},
  sortOrder: 0,
  version: 1,
  createdAt: '2026-11-25T08:00:00Z',
  ...extra,
})

const WORKPLACE_TYPES = [
  // Named in the Betrieb's correspondence language; the UI language (German) has its translation.
  entry('wt-1', 'Pont élévateur', { nameTranslations: { de: 'Hebebühne', it: 'Ponte sollevatore' }, isSample: true, seedCode: 'lift' }),
  entry('wt-2', 'Waschplatz', { isSample: false, seedCode: null }),
]
const TECHNICIAN_TYPES = [
  entry('tt-1', 'Automobil-Mechatroniker', { isSample: true, seedCode: 'mechatronic', rank: null, countedTimeFactor: null }),
  entry('tt-2', 'Werkstattchef', { isSample: false, seedCode: null, rank: 1, countedTimeFactor: '1.20' }),
]
const QUALIFICATIONS = [entry('q-1', 'Hochvolt', { isMandatory: true })]

const resource = (id: string, extra: Record<string, unknown>) => ({
  id,
  kind: 'person',
  locationId: 'loc-1',
  locationLabel: 'Hauptsitz',
  userId: null,
  userLabel: null,
  personActsHere: null,
  name: null,
  workplaceTypeId: null,
  technicianTypeId: null,
  qualificationIds: [],
  workingHours: [],
  workingHoursValidFrom: null,
  workingHoursNextFrom: null,
  isActive: true,
  sortOrder: 0,
  version: 1,
  createdAt: '2026-11-25T08:00:00Z',
  ...extra,
})

const RESOURCES = [
  resource('r-1', {
    userId: 'user-9',
    userLabel: 'Lea Meier',
    personActsHere: true,
    technicianTypeId: 'tt-2',
    qualificationIds: ['q-1'],
    workingHours: [{ weekday: 1, startsAt: '07:30:00', endsAt: '12:00:00', secondStartsAt: '13:00:00', secondEndsAt: '17:00:00' }],
    workingHoursValidFrom: '2026-01-01',
    version: 3,
  }),
  resource('r-2', { userId: 'user-8', userLabel: 'Marco Rossi', personActsHere: false }),
  resource('r-3', {
    kind: 'workplace',
    locationId: 'loc-2',
    locationLabel: 'Filiale',
    name: 'Bühne 1',
    workplaceTypeId: 'wt-1',
  }),
]

const planningDeclaration = (key: string, extra: Record<string, unknown>) => ({
  key,
  area: 'planning',
  module: 'aftersales',
  kind: 'number',
  whenNotSet: 'refuses',
  actsAs: null,
  minimum: '5',
  maximum: '60',
  decimals: 0,
  unit: 'minutes',
  choices: [],
  checklistItem: true,
  checklistBlocks: null,
  choiceRequires: [],
  divides: null,
  multipleOf: null,
  ...extra,
})
const notSet = { locationId: null, isSet: false, value: null, version: 0, changedAt: null, changedBy: null, fitsDeclaration: true }
const SETTINGS = {
  area: 'planning',
  showsLocations: true,
  locations: [
    { id: 'loc-1', name: 'Hauptsitz', isActive: true },
    { id: 'loc-2', name: 'Filiale', isActive: true },
  ],
  settings: [
    { declaration: planningDeclaration('planning.grid_minutes', { divides: '60' }), dealership: notSet, locations: [] },
    {
      declaration: planningDeclaration('planning.slot_minutes', { maximum: '480', multipleOf: 'planning.grid_minutes' }),
      dealership: notSet,
      locations: [],
    },
  ],
}

function install(options: { canWrite?: boolean; extra?: FakeRoute[] } = {}) {
  const canWrite = options.canWrite ?? true
  return installFakeBackend([
    ...(options.extra ?? []),
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'user-1', firstName: 'Anna', lastName: 'Muster', email: 'anna@example.ch' },
        activeDealership: { id: 'dealership-1', legalName: 'Garage Muster AG', status: 'active' },
        memberships: [{ id: 'dealership-1', legalName: 'Garage Muster AG' }],
        entitlements: ALL_ENTITLEMENTS,
        isActiveDealershipManager: canWrite,
        // An aftersales role reads the row; only the manager writes it.
        writableCapabilities: canWrite
          ? ALL_GATED_CAPABILITIES
          : ALL_GATED_CAPABILITIES.filter((capability) => capability !== 'planner_resources'),
      }),
    },
    { method: 'GET', match: new RegExp(`${PLANNING}/workplace-types$`), handler: () => ({ items: WORKPLACE_TYPES }) },
    { method: 'GET', match: new RegExp(`${PLANNING}/technician-types$`), handler: () => ({ items: TECHNICIAN_TYPES }) },
    { method: 'GET', match: new RegExp(`${PLANNING}/qualifications$`), handler: () => ({ items: QUALIFICATIONS }) },
    { method: 'GET', match: new RegExp(`${PLANNING}/resources$`), handler: () => ({ items: RESOURCES }) },
    {
      method: 'GET',
      match: new RegExp(`${PLANNING}/person-candidates$`),
      handler: () => ({ items: [{ userId: 'user-7', displayName: 'Nina Keller' }] }),
    },
    {
      method: 'GET',
      match: new RegExp(`${BASE.source}/locations$`),
      handler: () => ({
        items: [
          { id: 'loc-1', name: 'Hauptsitz', isActive: true },
          { id: 'loc-2', name: 'Filiale', isActive: true },
        ],
      }),
    },
    { method: 'GET', match: new RegExp(`${BASE.source}/setting-areas/planning$`), handler: () => SETTINGS },
  ])
}

afterEach(() => {
  cleanup()
})

const render = () => renderWithProviders(<PlannerResourcesPage />, { route: '/administration/workshop/planner-resources' })
const listTable = (list: string) => screen.findByRole('table', { name: i18n.t(`plannerResources.${list}.title`) })
const resourcesAt = (location: string) =>
  screen.findByRole('table', { name: i18n.t('plannerResources.resources.tableLabel', { location }) })
const calls = (backend: { calls: RecordedCall[] }, method: string, path: RegExp) =>
  backend.calls.filter((call) => call.method === method && path.test(call.pathname))

describe('PlannerResourcesPage (KAN-808)', () => {
  it('lists the types in the UI language, marks a sample, and confirms it with its version', async () => {
    const backend = install({
      extra: [
        {
          method: 'POST',
          match: new RegExp(`${PLANNING}/workplace-types/wt-1/confirmation$`),
          handler: () => ({ ...WORKPLACE_TYPES[0], isSample: false, version: 2 }),
        },
      ],
    })
    render()
    const workplaceTypes = await listTable('workplaceTypes')
    // Ruling 176: the German translation, not the stored French name.
    const lift = within(workplaceTypes).getByRole('row', { name: (n) => n.includes('Hebebühne') })
    expect(within(workplaceTypes).queryByText('Pont élévateur')).toBeNull()
    expect(within(lift).getByText(i18n.t('plannerResources.samples.badge'))).toBeInTheDocument()
    const washing = within(workplaceTypes).getByRole('row', { name: (n) => n.includes('Waschplatz') })
    expect(within(washing).queryByText(i18n.t('plannerResources.samples.badge'))).toBeNull()
    expect(within(washing).queryByRole('button', { name: (n) => n.startsWith(i18n.t('plannerResources.samples.confirm')) })).toBeNull()
    // A type a resource uses cannot be deleted.
    expect(within(lift).getByRole('button', { name: i18n.t('plannerResources.actions.deleteNamed', { name: 'Hebebühne' }) })).toBeDisabled()
    expect(within(washing).getByRole('button', { name: i18n.t('plannerResources.actions.deleteNamed', { name: 'Waschplatz' }) })).toBeEnabled()

    // Technician types: rank and counted-time factor; a sample has neither.
    const technicianTypes = await listTable('technicianTypes')
    const chief = within(technicianTypes).getByRole('row', { name: (n) => n.includes('Werkstattchef') })
    expect(within(chief).getByText('1.20')).toBeInTheDocument()
    const mechatronic = within(technicianTypes).getByRole('row', { name: (n) => n.includes('Automobil-Mechatroniker') })
    expect(within(mechatronic).getByText(i18n.t('plannerResources.technicianTypes.noFactor'))).toBeInTheDocument()
    expect(within(mechatronic).getByText(i18n.t('plannerResources.samples.badge'))).toBeInTheDocument()

    // Qualifications: «mandatory» shown.
    const qualifications = await listTable('qualifications')
    const highVoltage = within(qualifications).getByRole('row', { name: (n) => n.includes('Hochvolt') })
    expect(within(highVoltage).getByText(i18n.t('plannerResources.qualifications.mandatory'))).toBeInTheDocument()

    await userEvent.click(
      within(lift).getByRole('button', { name: i18n.t('plannerResources.samples.confirmNamed', { name: 'Hebebühne' }) }),
    )
    await waitFor(() => expect(calls(backend, 'POST', /\/workplace-types\/wt-1\/confirmation$/)).toHaveLength(1))
    expect(calls(backend, 'POST', /\/confirmation$/)[0].headers.get('If-Match')).toBe('1')
  })

  it('changes a technician type’s factor and rank, sending only what changed with If-Match', async () => {
    const backend = install({
      extra: [{ method: 'PATCH', match: new RegExp(`${PLANNING}/technician-types/tt-2$`), handler: () => TECHNICIAN_TYPES[1] }],
    })
    render()
    const technicianTypes = await listTable('technicianTypes')
    await userEvent.click(
      within(technicianTypes).getByRole('button', { name: i18n.t('plannerResources.actions.editNamed', { name: 'Werkstattchef' }) }),
    )
    const dialog = await screen.findByRole('dialog', { name: i18n.t('plannerResources.technicianTypes.editTitle') })
    const factor = within(dialog).getByRole('textbox', { name: (n) => n.startsWith(i18n.t('plannerResources.entryDialog.factor')) })
    await userEvent.clear(factor)
    await userEvent.type(factor, '1.25')
    const rank = within(dialog).getByRole('textbox', { name: (n) => n.startsWith(i18n.t('plannerResources.entryDialog.rank')) })
    await userEvent.clear(rank)
    await userEvent.type(rank, '2')
    await userEvent.click(within(dialog).getByRole('button', { name: i18n.t('common.save') }))
    await waitFor(() => expect(calls(backend, 'PATCH', /\/technician-types\/tt-2$/)).toHaveLength(1))
    const patch = calls(backend, 'PATCH', /\/technician-types\/tt-2$/)[0]
    expect(patch.headers.get('If-Match')).toBe('1')
    // A decimal string (ADR-217); the name and translations are not sent, unchanged.
    expect(patch.body).toEqual({ rank: 2, countedTimeFactor: '1.25' })
  })

  it('rank and factor keep what is typed; a fraction of a rank and a lone «-» or «.» send nothing (KAN-1652)', async () => {
    const user = userEvent.setup()
    const backend = install()
    render()
    const technicianTypes = await listTable('technicianTypes')
    await user.click(within(technicianTypes).getByRole('button', { name: i18n.t('plannerResources.actions.editNamed', { name: 'Werkstattchef' }) }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('plannerResources.technicianTypes.editTitle') })
    const field = (key: 'rank' | 'factor') =>
      within(dialog).getByRole('textbox', { name: (n) => n.startsWith(i18n.t(`plannerResources.entryDialog.${key}`)) })
    const save = () => user.click(within(dialog).getByRole('button', { name: i18n.t('common.save') }))

    expect(await beginningsLost(user, field('rank'))).toEqual([])
    await save()
    expect(await within(dialog).findByText(i18n.t('common.notYetANumber'))).toBeInTheDocument()
    await keyByKey(user, field('rank'), '1.5')
    await save()
    expect(await within(dialog).findByText(i18n.t('common.wholeNumber'))).toBeInTheDocument()
    // KAN-1714: out of its bounds, the field names them.
    await keyByKey(user, field('rank'), '0.5')
    await save()
    expect(await within(dialog).findByText(i18n.t('common.notBetween', { lowest: '1', highest: '99' }))).toBeInTheDocument()
    await keyByKey(user, field('rank'), '1')

    // A lone «.» read as «no factor» would have cleared the stored one.
    expect(await beginningsLost(user, field('factor'))).toEqual([])
    await keyByKey(user, field('factor'), '.')
    await save()
    expect(await within(dialog).findByText(i18n.t('common.notYetANumber'))).toBeInTheDocument()
    expect(calls(backend, 'PATCH', /\/technician-types\//)).toHaveLength(0)
  })

  it('the order of a resource keeps what is typed; a fraction and a lone «-» send nothing (KAN-1652)', async () => {
    const user = userEvent.setup()
    const backend = install()
    render()
    const filiale = await resourcesAt('Filiale')
    await user.click(within(filiale).getByRole('button', { name: i18n.t('plannerResources.actions.editNamed', { name: 'Bühne 1' }) }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('plannerResources.resourceDialog.workplaceEditTitle') })
    const order = within(dialog).getByRole('textbox', { name: (n) => n.startsWith(i18n.t('plannerResources.resourceDialog.sortOrder')) })
    const save = () => user.click(within(dialog).getByRole('button', { name: i18n.t('common.save') }))

    expect(await beginningsLost(user, order)).toEqual([])
    await save()
    expect(await within(dialog).findByText(i18n.t('common.notYetANumber'))).toBeInTheDocument()
    await keyByKey(user, order, '0.5')
    await save()
    expect(await within(dialog).findByText(i18n.t('common.wholeNumber'))).toBeInTheDocument()
    await keyByKey(user, order, '-5')
    await save()
    expect(await within(dialog).findByText(i18n.t('common.notBetween', { lowest: '0', highest: "9'999" }))).toBeInTheDocument()
    expect(calls(backend, 'PATCH', /\/resources\//)).toHaveLength(0)
  })

  // KAN-847 — the save is never held back: it says what is missing or wrong and sends nothing.
  it('an entry without a name says so on save and sends nothing', async () => {
    const backend = install({
      extra: [{ method: 'PATCH', match: new RegExp(`${PLANNING}/technician-types/tt-2$`), handler: () => TECHNICIAN_TYPES[1] }],
    })
    render()
    const technicianTypes = await listTable('technicianTypes')
    await userEvent.click(
      within(technicianTypes).getByRole('button', { name: i18n.t('plannerResources.actions.editNamed', { name: 'Werkstattchef' }) }),
    )
    const dialog = await screen.findByRole('dialog', { name: i18n.t('plannerResources.technicianTypes.editTitle') })
    const [name] = within(dialog).getAllByRole('textbox', { name: (n) => n.startsWith(i18n.t('plannerResources.entryDialog.name')) })
    await userEvent.clear(name)
    const save = within(dialog).getByRole('button', { name: i18n.t('common.save') })
    expect(save).toBeEnabled()
    await userEvent.click(save)
    expect(within(dialog).getByText(i18n.t('plannerResources.missing.name'))).toBeInTheDocument()
    expect(calls(backend, 'PATCH', /\/technician-types\/tt-2$/)).toHaveLength(0)
  })

  it('adds a qualification with its translations and «mandatory»', async () => {
    const backend = install({
      extra: [{ method: 'POST', match: new RegExp(`${PLANNING}/qualifications$`), handler: () => QUALIFICATIONS[0] }],
    })
    render()
    await listTable('qualifications')
    await userEvent.click(screen.getByRole('button', { name: i18n.t('plannerResources.qualifications.add') }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('plannerResources.qualifications.createTitle') })
    const [name] = within(dialog).getAllByRole('textbox', { name: (n) => n.startsWith(i18n.t('plannerResources.entryDialog.name')) })
    await userEvent.type(name, 'Klimaanlage')
    await userEvent.type(
      within(dialog).getByRole('textbox', {
        name: i18n.t('plannerResources.entryDialog.translation', { language: i18n.t('plannerResources.languages.fr') }),
      }),
      'Climatisation',
    )
    await userEvent.click(
      within(dialog).getByRole('checkbox', { name: (n) => n.startsWith(i18n.t('plannerResources.entryDialog.mandatory')) }),
    )
    await userEvent.click(within(dialog).getByRole('button', { name: i18n.t('common.save') }))
    await waitFor(() => expect(calls(backend, 'POST', /\/qualifications$/)).toHaveLength(1))
    expect(calls(backend, 'POST', /\/qualifications$/)[0].body).toEqual({
      name: 'Klimaanlage',
      nameTranslations: { fr: 'Climatisation' },
      isMandatory: true,
    })
  })

  it('adds a person picked from the candidates with the kit’s Picker', async () => {
    const backend = install({
      extra: [{ method: 'POST', match: new RegExp(`${PLANNING}/resources$`), handler: () => RESOURCES[0] }],
    })
    render()
    await resourcesAt('Hauptsitz')
    await userEvent.click(screen.getByRole('button', { name: i18n.t('plannerResources.resources.addPerson') }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('plannerResources.resourceDialog.personCreateTitle') })
    // KAN-847: an empty form is submitted, says what is missing and sends nothing.
    await userEvent.click(within(dialog).getByRole('button', { name: i18n.t('common.save') }))
    expect(within(dialog).getByText(i18n.t('plannerResources.missing.person'))).toBeInTheDocument()
    expect(within(dialog).getByText(i18n.t('plannerResources.missing.location'))).toBeInTheDocument()
    expect(calls(backend, 'POST', /\/planning\/resources$/)).toHaveLength(0)
    await userEvent.click(within(dialog).getByRole('button', { name: i18n.t('plannerResources.resourceDialog.choosePerson') }))
    await userEvent.type(
      await screen.findByRole('textbox', { name: i18n.t('plannerResources.resourceDialog.searchPerson') }),
      'Nin',
    )
    await userEvent.click(await screen.findByText('Nina Keller'))
    const form = await screen.findByRole('dialog', { name: i18n.t('plannerResources.resourceDialog.personCreateTitle') })
    expect(within(form).getByText('Nina Keller')).toBeInTheDocument()
    // Two locations: none is chosen for the manager.
    await userEvent.click(within(form).getByRole('textbox', { name: (n) => n.startsWith(i18n.t('plannerResources.columns.location')) }))
    await userEvent.click(await screen.findByRole('option', { name: 'Filiale' }))
    await userEvent.click(within(form).getByRole('button', { name: i18n.t('common.save') }))
    await waitFor(() => expect(calls(backend, 'POST', /\/planning\/resources$/)).toHaveLength(1))
    expect(calls(backend, 'POST', /\/planning\/resources$/)[0].body).toEqual({
      kind: 'person',
      userId: 'user-7',
      locationId: 'loc-2',
      technicianTypeId: null,
      qualificationIds: [],
      sortOrder: 0,
    })
  })

  // KAN-1872 (ADR-522): the hours are entered in the person's working patterns.
  it('shows a person’s hours without inputs, also to the manager', async () => {
    install()
    render()
    const hauptsitz = await resourcesAt('Hauptsitz')
    await userEvent.click(
      within(hauptsitz).getByRole('button', { name: i18n.t('plannerResources.hours.openNamed', { name: 'Lea Meier' }) }),
    )
    const dialog = await screen.findByRole('dialog', { name: i18n.t('plannerResources.hours.title', { name: 'Lea Meier' }) })
    const monday = within(dialog).getByRole('row', { name: (n) => n.startsWith(i18n.t('locations.hours.weekdays.1')) })
    expect(monday).toHaveTextContent('07:3012:0013:0017:00')
    expect(within(dialog).queryByRole('textbox')).toBeNull()
    expect(within(dialog).queryByRole('checkbox')).toBeNull()
    expect(within(dialog).queryByRole('button', { name: i18n.t('common.save') })).toBeNull()
    expect(within(dialog).getByText('Die Arbeitszeiten dieser Woche.')).toBeInTheDocument()
    expect(within(dialog).getByRole('link', { name: 'Arbeitszeit beim Benutzer öffnen' })).toHaveAttribute(
      'href',
      '/administration/business/users/user-9?tab=worktime',
    )
  })

  it('says from which day hours apply that have not started, or replace the ones of today', async () => {
    const rows = RESOURCES.map((r) => (r.kind === 'person' ? { ...r, workingHoursNextFrom: '2027-01-11' } : r))
    install({ extra: [{ method: 'GET', match: new RegExp(`${PLANNING}/resources(\\?|$)`), handler: () => ({ items: rows }) }] })
    render()
    const hauptsitz = await resourcesAt('Hauptsitz')
    const open = (name: string) => within(hauptsitz).getByRole('button', { name: i18n.t('plannerResources.hours.openNamed', { name }) })
    expect(open('Marco Rossi')).toHaveTextContent('Ab 11.01.2027')
    await userEvent.click(open('Marco Rossi'))
    const marco = await screen.findByRole('dialog', { name: i18n.t('plannerResources.hours.title', { name: 'Marco Rossi' }) })
    expect(within(marco).getByText('Heute gilt noch keine Arbeitszeit. Die erste beginnt am 11.01.2027.')).toBeInTheDocument()
    expect(within(marco).queryByRole('table')).toBeNull()
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    await userEvent.click(open('Lea Meier'))
    const lea = await screen.findByRole('dialog', { name: i18n.t('plannerResources.hours.title', { name: 'Lea Meier' }) })
    expect(within(lea).getByText('Die Arbeitszeiten dieser Woche. Ab 11.01.2027 gilt eine neue Arbeitszeit.')).toBeInTheDocument()
  })

  it('tells a person who does not work from one whose hours are not entered', async () => {
    const rows = RESOURCES.map((r) => (r.id === 'r-1' ? { ...r, workingHours: [], workingHoursValidFrom: '2026-01-01' } : r))
    install({ extra: [{ method: 'GET', match: new RegExp(`${PLANNING}/resources(\\?|$)`), handler: () => ({ items: rows }) }] })
    render()
    const hauptsitz = await resourcesAt('Hauptsitz')
    const row = (name: string) => within(hauptsitz).getByRole('row', { name: (n) => n.includes(name) })
    expect(row('Marco Rossi')).toHaveTextContent(i18n.t('plannerResources.hours.notEntered'))
    expect(row('Lea Meier')).toHaveTextContent(i18n.t('plannerResources.hours.days', { count: 0 }))
    await userEvent.click(within(row('Lea Meier')).getByRole('button', { name: i18n.t('plannerResources.hours.openNamed', { name: 'Lea Meier' }) }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('plannerResources.hours.title', { name: 'Lea Meier' }) })
    expect(within(dialog).getAllByText(i18n.t('plannerResources.hours.off'))).toHaveLength(7)
  })

  it('marks a person who no longer works in the Betrieb, groups by location and filters one', async () => {
    install()
    render()
    const hauptsitz = await resourcesAt('Hauptsitz')
    const marco = within(hauptsitz).getByRole('row', { name: (n) => n.includes('Marco Rossi') })
    expect(within(marco).getByText(i18n.t('plannerResources.status.noLongerWorksHere'))).toBeInTheDocument()
    const lea = within(hauptsitz).getByRole('row', { name: (n) => n.includes('Lea Meier') })
    expect(within(lea).queryByText(i18n.t('plannerResources.status.noLongerWorksHere'))).toBeNull()
    expect(within(lea).getByText('Hochvolt')).toBeInTheDocument()
    expect(within(lea).getByText('Werkstattchef')).toBeInTheDocument()
    // The workplace sits at the other location, typed in the UI language.
    const filiale = await resourcesAt('Filiale')
    expect(within(filiale).getByText('Bühne 1')).toBeInTheDocument()
    expect(within(filiale).getByText('Hebebühne')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('textbox', { name: i18n.t('plannerResources.resources.filter') }))
    await userEvent.click(await screen.findByRole('option', { name: 'Filiale' }))
    await waitFor(() =>
      expect(
        screen.queryByRole('table', { name: i18n.t('plannerResources.resources.tableLabel', { location: 'Hauptsitz' }) }),
      ).toBeNull(),
    )
    expect(await resourcesAt('Filiale')).toBeInTheDocument()
  })

  it('deactivates a resource after saying what happens to its bookings, with If-Match', async () => {
    const backend = install({
      extra: [{ method: 'PATCH', match: new RegExp(`${PLANNING}/resources/r-1$`), handler: () => RESOURCES[0] }],
    })
    render()
    const hauptsitz = await resourcesAt('Hauptsitz')
    await userEvent.click(
      within(hauptsitz).getByRole('button', { name: i18n.t('plannerResources.actions.deactivateNamed', { name: 'Lea Meier' }) }),
    )
    const dialog = await screen.findByRole('dialog', { name: i18n.t('plannerResources.deactivate.title') })
    expect(within(dialog).getByText(i18n.t('plannerResources.deactivate.body', { name: 'Lea Meier' }))).toBeInTheDocument()
    await userEvent.click(within(dialog).getByRole('button', { name: i18n.t('plannerResources.actions.deactivate') }))
    await waitFor(() => expect(calls(backend, 'PATCH', /\/resources\/r-1$/)).toHaveLength(1))
    const patch = calls(backend, 'PATCH', /\/resources\/r-1$/)[0]
    expect(patch.headers.get('If-Match')).toBe('3')
    expect(patch.body).toEqual({ isActive: false })
  })

  it('shows a refusal in the UI language and offers a reload only for a stale version', async () => {
    const backend = install({
      extra: [
        {
          method: 'POST',
          match: new RegExp(`${PLANNING}/workplace-types/wt-1/confirmation$`),
          handler: () =>
            status(409, { error: { code: 'conflict', message: 'stale', details: { currentVersion: 2, ifMatchVersion: 1 } } }),
        },
        {
          method: 'DELETE',
          match: new RegExp(`${PLANNING}/workplace-types/wt-2$`),
          handler: () =>
            status(409, { error: { code: 'conflict', message: 'in use', details: { reason: 'planning_list_entry_in_use' } } }),
        },
      ],
    })
    render()
    const workplaceTypes = await listTable('workplaceTypes')
    // A business refusal: its sentence, no reload.
    await userEvent.click(
      within(workplaceTypes).getByRole('button', { name: i18n.t('plannerResources.actions.deleteNamed', { name: 'Waschplatz' }) }),
    )
    const confirm = await screen.findByRole('dialog', { name: i18n.t('plannerResources.workplaceTypes.deleteTitle') })
    await userEvent.click(within(confirm).getByRole('button', { name: i18n.t('plannerResources.actions.delete') }))
    expect(
      await within(confirm).findByText(i18n.t(refusalReasonKey('planning_list_entry_in_use')!)),
    ).toBeInTheDocument()
    expect(within(confirm).queryByRole('button', { name: i18n.t('common.inlineEdit.reload') })).toBeNull()
    await userEvent.click(within(confirm).getByRole('button', { name: i18n.t('common.cancel') }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())

    // A stale version: the refusal and «Neu laden», which reads the lists again.
    await userEvent.click(
      within(workplaceTypes).getByRole('button', { name: i18n.t('plannerResources.samples.confirmNamed', { name: 'Hebebühne' }) }),
    )
    const alert = await screen.findByRole('alert')
    expect(within(alert).getByText(i18n.t('apiRefusal.staleVersion'))).toBeInTheDocument()
    const before = calls(backend, 'GET', /\/workplace-types$/).length
    await userEvent.click(within(alert).getByRole('button', { name: i18n.t('common.inlineEdit.reload') }))
    await waitFor(() => expect(calls(backend, 'GET', /\/workplace-types$/).length).toBeGreaterThan(before))
  })

  it('without the write: no add, edit, confirm or delete; the working week opens read-only', async () => {
    const backend = install({ canWrite: false })
    render()
    const workplaceTypes = await listTable('workplaceTypes')
    expect(screen.getByText(i18n.t('plannerResources.readOnly'))).toBeInTheDocument()
    // The sample is still shown as one — only its confirmation is the manager's.
    expect(within(workplaceTypes).getByText(i18n.t('plannerResources.samples.badge'))).toBeInTheDocument()
    expect(within(workplaceTypes).queryByRole('button')).toBeNull()
    expect(screen.queryByRole('button', { name: i18n.t('plannerResources.workplaceTypes.add') })).toBeNull()
    expect(screen.queryByRole('button', { name: i18n.t('plannerResources.resources.addPerson') })).toBeNull()
    const hauptsitz = await resourcesAt('Hauptsitz')
    expect(
      within(hauptsitz).queryByRole('button', { name: i18n.t('plannerResources.actions.editNamed', { name: 'Lea Meier' }) }),
    ).toBeNull()
    expect(
      within(hauptsitz).queryByRole('button', { name: i18n.t('plannerResources.actions.deactivateNamed', { name: 'Lea Meier' }) }),
    ).toBeNull()
    await userEvent.click(
      within(hauptsitz).getByRole('button', { name: i18n.t('plannerResources.hours.openNamed', { name: 'Lea Meier' }) }),
    )
    const dialog = await screen.findByRole('dialog', { name: i18n.t('plannerResources.hours.title', { name: 'Lea Meier' }) })
    expect(within(dialog).getByText('07:30')).toBeInTheDocument()
    expect(within(dialog).queryByRole('textbox')).toBeNull()
    expect(within(dialog).queryByRole('button', { name: i18n.t('common.save') })).toBeNull()
    // The user's page is Verwaltung's: whoever may not open it gets no link.
    expect(within(dialog).queryByRole('link')).toBeNull()
    // The candidates are read under the write row: a reader never asks.
    expect(calls(backend, 'GET', /\/person-candidates$/)).toEqual([])
  })

  // KAN-910 criterion 27 (D-A-48): the rows are Erweitert › Grundwerte's; here one line says them.
  it('shows the grid and the slot in one read-only line, with the way to change them', async () => {
    install()
    render()
    const change = await screen.findByRole('link', { name: 'Grundwerte ändern' })
    expect(change).toHaveAttribute('href', '/administration/advanced/base-values')
    const line = change.closest<HTMLElement>('[data-hint-line]')!
    expect(line).toHaveTextContent(`${i18n.t('settings.keys.planning.grid_minutes.label')}: nicht angegeben`)
    expect(line).toHaveTextContent(`${i18n.t('settings.keys.planning.slot_minutes.label')}: nicht angegeben`)
    expect(screen.queryByRole('table', { name: i18n.t('settings.tableLabel') })).not.toBeInTheDocument()
  })

  // KAN-842 — the review follow-ups of KAN-808 PR-2.
  it('creates a workplace with its name, location and type', async () => {
    const backend = install({
      extra: [{ method: 'POST', match: new RegExp(`${PLANNING}/resources$`), handler: () => status(201, RESOURCES[2]) }],
    })
    render()
    await resourcesAt('Hauptsitz')
    await userEvent.click(screen.getByRole('button', { name: i18n.t('plannerResources.resources.addWorkplace') }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('plannerResources.resourceDialog.workplaceCreateTitle') })
    await userEvent.type(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(i18n.t('plannerResources.resourceDialog.workplaceName')) }), 'Bühne 2')
    await userEvent.click(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(i18n.t('plannerResources.columns.location')) }))
    await userEvent.click(await screen.findByRole('option', { name: 'Filiale' }))
    await userEvent.click(within(dialog).getByRole('textbox', { name: i18n.t('plannerResources.columns.workplaceType') }))
    await userEvent.click(await screen.findByRole('option', { name: 'Waschplatz' }))
    await userEvent.click(within(dialog).getByRole('button', { name: i18n.t('common.save') }))

    await waitFor(() => expect(calls(backend, 'POST', /\/planning\/resources$/)).toHaveLength(1))
    expect(calls(backend, 'POST', /\/planning\/resources$/)[0].body).toEqual({
      kind: 'workplace', locationId: 'loc-2', sortOrder: 0, name: 'Bühne 2', workplaceTypeId: 'wt-2',
    })
  })

  it('edits a workplace sending only what changed, with If-Match', async () => {
    const backend = install({
      extra: [{ method: 'PATCH', match: new RegExp(`${PLANNING}/resources/r-3$`), handler: () => ({ ...RESOURCES[2], name: 'Bühne 9', version: 2 }) }],
    })
    render()
    const filiale = await resourcesAt('Filiale')
    await userEvent.click(within(filiale).getByRole('button', { name: i18n.t('plannerResources.actions.editNamed', { name: 'Bühne 1' }) }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('plannerResources.resourceDialog.workplaceEditTitle') })
    const nameField = within(dialog).getByRole('textbox', { name: (n) => n.startsWith(i18n.t('plannerResources.resourceDialog.workplaceName')) })
    await userEvent.clear(nameField)
    await userEvent.type(nameField, 'Bühne 9')
    await userEvent.click(within(dialog).getByRole('button', { name: i18n.t('common.save') }))

    await waitFor(() => expect(calls(backend, 'PATCH', /\/resources\/r-3$/)).toHaveLength(1))
    const patch = calls(backend, 'PATCH', /\/resources\/r-3$/)[0]
    expect(patch.body).toEqual({ name: 'Bühne 9' })
    expect(patch.headers.get('If-Match')).toBe('1')
  })

  it('edits a person sending only what changed, and says what moving to another location does', async () => {
    const backend = install({
      extra: [{ method: 'PATCH', match: new RegExp(`${PLANNING}/resources/r-1$`), handler: () => ({ ...RESOURCES[0], locationId: 'loc-2', version: 4 }) }],
    })
    render()
    const hauptsitz = await resourcesAt('Hauptsitz')
    await userEvent.click(within(hauptsitz).getByRole('button', { name: i18n.t('plannerResources.actions.editNamed', { name: 'Lea Meier' }) }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('plannerResources.resourceDialog.personEditTitle') })
    expect(within(dialog).queryByText(i18n.t('plannerResources.resourceDialog.movingNote'))).toBeNull()
    await userEvent.click(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(i18n.t('plannerResources.columns.location')) }))
    await userEvent.click(await screen.findByRole('option', { name: 'Filiale' }))
    expect(within(dialog).getByText(i18n.t('plannerResources.resourceDialog.movingNote'))).toBeInTheDocument()
    await userEvent.click(within(dialog).getByRole('button', { name: i18n.t('common.save') }))

    await waitFor(() => expect(calls(backend, 'PATCH', /\/resources\/r-1$/)).toHaveLength(1))
    const patch = calls(backend, 'PATCH', /\/resources\/r-1$/)[0]
    expect(patch.body).toEqual({ locationId: 'loc-2' })
    expect(patch.headers.get('If-Match')).toBe('3')
  })

  it('reactivates a resource with If-Match, once however often it is clicked', async () => {
    const inactive = resource('r-4', { kind: 'workplace', name: 'Bühne alt', isActive: false, version: 5 })
    let release: () => void = () => {}
    const backend = install({
      extra: [
        { method: 'GET', match: new RegExp(`${PLANNING}/resources$`), handler: () => ({ items: [...RESOURCES, inactive] }) },
        {
          method: 'PATCH',
          match: new RegExp(`${PLANNING}/resources/r-4$`),
          // Held until the test lets it go: the second click lands while the first is in flight.
          handler: () => new Promise((resolve) => { release = () => resolve({ ...inactive, isActive: true, version: 6 }) }),
        },
      ],
    })
    render()
    const hauptsitz = await resourcesAt('Hauptsitz')
    const reactivate = within(hauptsitz).getByRole('button', { name: i18n.t('plannerResources.actions.reactivateNamed', { name: 'Bühne alt' }) })
    await userEvent.dblClick(reactivate)
    await waitFor(() => expect(calls(backend, 'PATCH', /\/resources\/r-4$/)).toHaveLength(1))
    release()
    await waitFor(() => expect(calls(backend, 'GET', /\/planning\/resources$/).length).toBeGreaterThan(1))
    const patches = calls(backend, 'PATCH', /\/resources\/r-4$/)
    expect(patches).toHaveLength(1)
    expect(patches[0].body).toEqual({ isActive: true })
    expect(patches[0].headers.get('If-Match')).toBe('5')
  })

  it('confirms every open sample of a list in one change, each with its version, and says which were not (KAN-1639)', async () => {
    const samples = [
      WORKPLACE_TYPES[0],
      entry('wt-3', 'Diagnoseplatz', { isSample: true, seedCode: 'diagnosis', version: 4 }),
      entry('wt-4', 'Achsvermessung', { isSample: true, seedCode: 'alignment' }),
    ]
    const backend = install({
      extra: [
        { method: 'GET', match: new RegExp(`${PLANNING}/workplace-types$`), handler: () => ({ items: [...samples, WORKPLACE_TYPES[1]] }) },
        {
          method: 'POST',
          match: new RegExp(`${PLANNING}/workplace-types/confirmations$`),
          handler: () => ({
            confirmed: [{ ...samples[0], isSample: false, version: 2 }, { ...samples[1], isSample: false, version: 5 }],
            refused: [{ id: 'wt-4', reason: 'stale_version', currentVersion: 2 }],
          }),
        },
      ],
    })
    render()
    const title = i18n.t('plannerResources.workplaceTypes.title')
    await listTable('workplaceTypes')
    // A list with one sample keeps its row's «Bestätigen» only.
    expect(screen.queryByRole('button', { name: i18n.t('plannerResources.samples.confirmAllNamed', { list: i18n.t('plannerResources.technicianTypes.title') }) })).toBeNull()

    await userEvent.click(screen.getByRole('button', { name: i18n.t('plannerResources.samples.confirmAllNamed', { list: title }) }))

    await waitFor(() => expect(calls(backend, 'POST', /\/workplace-types\/confirmations$/)).toHaveLength(1))
    const [sent] = calls(backend, 'POST', /\/workplace-types\/confirmations$/)
    expect(sent.body).toEqual({ entries: [{ id: 'wt-1', version: 1 }, { id: 'wt-3', version: 4 }, { id: 'wt-4', version: 1 }] })
    expect(calls(backend, 'POST', /\/confirmation$/)).toHaveLength(0)
    expect(await screen.findByText(i18n.t('plannerResources.samples.notConfirmed', { count: 1 }))).toBeInTheDocument()
    await waitFor(() => expect(calls(backend, 'GET', /\/workplace-types$/).length).toBeGreaterThan(1))
  })

  it('offers no «Alle bestätigen» without the write', async () => {
    install({ canWrite: false })
    render()
    await listTable('workplaceTypes')
    expect(screen.queryByRole('button', { name: (n) => n.startsWith(i18n.t('plannerResources.samples.confirmAll')) })).toBeNull()
  })

  it('confirms a sample once on a double click', async () => {

    let release: () => void = () => {}
    const backend = install({
      extra: [
        {
          method: 'POST',
          match: new RegExp(`${PLANNING}/workplace-types/wt-1/confirmation$`),
          handler: () => new Promise((resolve) => { release = () => resolve({ ...WORKPLACE_TYPES[0], isSample: false, version: 2 }) }),
        },
      ],
    })
    render()
    const workplaceTypes = await listTable('workplaceTypes')
    await userEvent.dblClick(within(workplaceTypes).getByRole('button', { name: i18n.t('plannerResources.samples.confirmNamed', { name: 'Hebebühne' }) }))
    await waitFor(() => expect(calls(backend, 'POST', /\/confirmation$/)).toHaveLength(1))
    release()
    await waitFor(() => expect(calls(backend, 'GET', /\/workplace-types$/).length).toBeGreaterThan(1))
    expect(calls(backend, 'POST', /\/confirmation$/)).toHaveLength(1)
    expect(screen.queryByText(i18n.t('apiRefusal.staleVersion'))).toBeNull()
  })

  it('a role that may not read sees the load error and no «you see the entries» note', async () => {
    const forbidden = () => status(403, { error: { code: 'forbidden', message: 'no', details: null } })
    install({
      canWrite: false,
      extra: [
        { method: 'GET', match: new RegExp(`${PLANNING}/workplace-types$`), handler: forbidden },
        { method: 'GET', match: new RegExp(`${PLANNING}/technician-types$`), handler: forbidden },
        { method: 'GET', match: new RegExp(`${PLANNING}/qualifications$`), handler: forbidden },
        { method: 'GET', match: new RegExp(`${PLANNING}/resources$`), handler: forbidden },
      ],
    })
    render()
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('plannerResources.readOnly'))).toBeNull()
  })

  it('groups the resources only once the locations are known: no «Standort inaktiv» meanwhile', async () => {
    let releaseLocations: () => void = () => {}
    install({
      extra: [
        {
          method: 'GET',
          match: new RegExp(`${BASE.source}/locations$`),
          handler: () =>
            new Promise((resolve) => {
              releaseLocations = () =>
                resolve({ items: [{ id: 'loc-1', name: 'Hauptsitz', isActive: true }, { id: 'loc-2', name: 'Filiale', isActive: true }] })
            }),
        },
      ],
    })
    render()
    await listTable('workplaceTypes')
    expect(screen.queryByText(i18n.t('plannerResources.resources.locationInactive'))).toBeNull()
    releaseLocations()
    await resourcesAt('Hauptsitz')
    expect(screen.queryByText(i18n.t('plannerResources.resources.locationInactive'))).toBeNull()
  })

  it('a failed read of the locations is said, not a silently missing resource list (KAN-842)', async () => {
    install({
      extra: [{ method: 'GET', match: new RegExp(`${BASE.source}/locations$`), handler: () => status(503, { error: { code: 'unavailable', message: 'down', details: null } }) }],
    })
    render()
    expect(await screen.findByRole('alert')).toBeInTheDocument()
  })
})
