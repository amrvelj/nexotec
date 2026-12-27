// @vitest-environment jsdom
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status, type FakeRoute, type RecordedCall } from '../../../test/fakeBackend'
import { LabourRatesPage } from './LabourRatesPage'

// KAN-806 — Dealer Administration › Labour rates (D-A-19; rulings 177, 178, 183).

const BASE = /^\/dealerships\/dealership-1/

const slot = (value: unknown, version = 0) => ({
  locationId: null,
  isSet: value !== null,
  value,
  version,
  changedAt: null,
  changedBy: null,
  fitsDeclaration: true,
})

const declaration = (key: string, kind: string, extra: Record<string, unknown> = {}) => ({
  key,
  area: 'labour_rates',
  module: 'aftersales',
  kind,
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
  ...extra,
})

function settings({
  entered = null as string | null,
  perHour = null as string | null,
  unit = null as string | null,
  locationEntered = null as string | null,
} = {}) {
  return {
    area: 'labour_rates',
    showsLocations: false,
    locations: [],
    settings: [
      {
        declaration: declaration('labour_rates.rates_entered', 'choice', { choices: ['net', 'gross'] }),
        dealership: slot(entered === null ? null : { choice: entered }, entered === null ? 0 : 1),
        locations:
          locationEntered === null ? [] : [{ ...slot({ choice: locationEntered }, 1), locationId: 'loc-1' }],
      },
      {
        declaration: declaration('labour_rates.time_unit', 'choice', {
          choices: ['hours', 'work_units'],
          whenNotSet: 'acts_as',
          actsAs: { choice: 'hours' },
          choiceRequires: [{ choice: 'work_units', key: 'labour_rates.work_units_per_hour' }],
        }),
        dealership: slot(unit === null ? null : { choice: unit }, unit === null ? 0 : 1),
        locations: [],
      },
      {
        declaration: declaration('labour_rates.work_units_per_hour', 'number'),
        dealership: slot(perHour === null ? null : { number: perHour }, perHour === null ? 0 : 1),
        locations: [],
      },
    ],
  }
}

const rate = (id: string, status: string, validFrom: string, amount = '150.0000') => ({
  id,
  locationId: 'loc-1',
  validFrom,
  amount,
  entered: 'net',
  status,
  withdrawnAt: null,
  version: 1,
  createdAt: '2026-11-25T08:00:00Z',
  createdBy: null,
})

const CATEGORY = {
  id: 'cat-1',
  name: 'Mechanik',
  nameTranslations: {},
  isActive: true,
  version: 1,
  createdAt: '2026-11-25T08:00:00Z',
  rates: [rate('rate-2', 'scheduled', '2026-12-01', '160.0000'), rate('rate-1', 'in_force', '2026-11-25')],
  members: [{ userId: 'user-9', displayName: 'Lea Meier', isActive: true }],
}

function install(
  options: {
    entered?: string | null
    perHour?: string | null
    unit?: string | null
    billingStep?: string | null
    locationEntered?: string | null
    categories?: unknown[]
    extra?: FakeRoute[]
  } = {},
) {
  return installFakeBackend([
    ...(options.extra ?? []),
    {
      method: 'GET',
      match: new RegExp(`${BASE.source}/labour-rate-categories$`),
      handler: () => ({ today: '2026-11-25', items: options.categories ?? [CATEGORY] }),
    },
    {
      method: 'GET',
      match: new RegExp(`${BASE.source}/setting-areas/labour_rates$`),
      handler: () =>
        settings({
          entered: options.entered ?? null,
          perHour: options.perHour ?? null,
          unit: options.unit ?? null,
          locationEntered: options.locationEntered ?? null,
        }),
    },
    {
      method: 'GET',
      match: new RegExp(`${BASE.source}/setting-areas/aftersales$`),
      handler: () => ({
        area: 'aftersales',
        showsLocations: false,
        locations: [],
        settings: [
          {
            declaration: declaration('aftersales.billing_step_minutes', 'number', { unit: 'minutes' }),
            dealership: slot(options.billingStep ? { number: options.billingStep } : null, options.billingStep ? 1 : 0),
            locations: [],
          },
        ],
      }),
    },
    {
      method: 'GET',
      match: new RegExp(`${BASE.source}/locations$`),
      handler: () => ({ items: [{ id: 'loc-1', name: 'Hauptsitz', isActive: true }] }),
    },
    {
      method: 'GET',
      match: new RegExp(`${BASE.source}/labour-rate-agreements$`),
      handler: () => ({ today: '2026-11-25', items: [], nextCursor: null }),
    },
    {
      method: 'GET',
      match: new RegExp(`${BASE.source}/labour-category-candidates$`),
      handler: () => ({ items: [{ userId: 'user-9', displayName: 'Lea Meier' }] }),
    },
  ])
}

afterEach(() => {
  cleanup()
})

/** The line saying the Grundwerte, found by its link. */
const hintLine = async () =>
  (await screen.findByRole('link', { name: 'Grundwerte ändern' })).closest<HTMLElement>('[data-hint-line]')!

const ratesTable = () => screen.findByRole('table', { name: i18n.t('labourRates.rates.title', { name: 'Mechanik' }) })

describe('LabourRatesPage (KAN-806)', () => {
  // A rate's validFrom is a calendar day (formatDateOnly): it must read the same far west of Zurich.
  let tz: string | undefined
  beforeAll(() => {
    tz = process.env.TZ
    process.env.TZ = 'Pacific/Honolulu'
  })
  afterAll(() => {
    if (tz === undefined) delete process.env.TZ
    else process.env.TZ = tz
  })

  it('shows each rate with its status; only a rate still to come can be withdrawn', async () => {
    install({ entered: 'net' })
    renderWithProviders(<LabourRatesPage />, { route: '/administration/workshop/labour-rates' })
    const table = await ratesTable()
    const scheduled = within(table).getByRole('row', { name: (n) => n.includes('01.12.2026') })
    const inForce = within(table).getByRole('row', { name: (n) => n.includes('25.11.2026') })
    expect(within(scheduled).getByText(i18n.t('labourRates.status.scheduled'))).toBeInTheDocument()
    expect(within(scheduled).getByText("CHF 160.00 netto")).toBeInTheDocument()
    expect(within(scheduled).getByRole('button', { name: i18n.t('labourRates.withdraw.action') })).toBeInTheDocument()
    // Ruling 178: a rate in use is never changed — no withdraw on it.
    expect(within(inForce).queryByRole('button', { name: i18n.t('labourRates.withdraw.action') })).toBeNull()
  })

  it('without O16 says so and offers no rate entry', async () => {
    install({ entered: null })
    renderWithProviders(<LabourRatesPage />, { route: '/administration/workshop/labour-rates' })
    expect(await screen.findByText(i18n.t('labourRates.settings.enteredNotSet'))).toBeInTheDocument()
    expect(screen.getByRole('button', { name: i18n.t('labourRates.rates.add') })).toBeDisabled()
  })

  // KAN-1336: a button that cannot be pressed says why, beside it.
  it('says beside «Ansatz erfassen» that the net or incl. VAT choice comes first', async () => {
    install({ entered: null })
    renderWithProviders(<LabourRatesPage />, { route: '/administration/workshop/labour-rates' })
    const add = await screen.findByRole('button', { name: i18n.t('labourRates.rates.add') })
    expect(add).toBeDisabled()
    expect(add).toHaveAccessibleDescription(
      'Legen Sie zuerst in den Grundwerten fest, ob Stundenansätze netto oder inkl. MWST erfasst werden.',
    )
  })

  it.each([
    ['without a category', []],
    ['with a deactivated category only', [{ ...CATEGORY, isActive: false }]],
  ])('says beside «Vereinbarung erfassen» that it needs an active category: %s', async (_name, categories) => {
    install({ entered: 'net', categories })
    renderWithProviders(<LabourRatesPage />, { route: '/administration/workshop/labour-rates' })
    const reason = await screen.findByText(
      'Dafür braucht es zuerst eine aktive Arbeitskategorie: Eine Vereinbarung gilt immer für eine Kategorie.',
    )
    expect(reason).toBeVisible()
    const add = screen.getByRole('button', { name: i18n.t('labourRates.agreements.add') })
    expect(add).toBeDisabled()
    expect(add).toHaveAccessibleDescription(reason.textContent ?? '')
  })

  it('gives no reason while both buttons can be pressed', async () => {
    install({ entered: 'net' })
    renderWithProviders(<LabourRatesPage />, { route: '/administration/workshop/labour-rates' })
    await ratesTable()
    expect(await screen.findByRole('button', { name: i18n.t('labourRates.agreements.add') })).toBeEnabled()
    expect(screen.getByRole('button', { name: i18n.t('labourRates.rates.add') })).toBeEnabled()
    expect(screen.queryByText(i18n.t('labourRates.rates.needsEntered'))).not.toBeInTheDocument()
    expect(screen.queryByText(i18n.t('labourRates.agreements.needsCategory'))).not.toBeInTheDocument()
  })

  it('enters a new rate from a date, typed as O16 says', async () => {
    const backend = install({
      entered: 'net',
      extra: [
        {
          method: 'POST',
          match: new RegExp(`${BASE.source}/labour-rate-categories/cat-1/rates$`),
          handler: () => CATEGORY,
        },
      ],
    })
    renderWithProviders(<LabourRatesPage />, { route: '/administration/workshop/labour-rates' })
    await ratesTable()
    await userEvent.click(screen.getByRole('button', { name: i18n.t('labourRates.rates.add') }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('labourRates.rateDialog.title', { name: 'Mechanik' }) })
    expect(within(dialog).getByText(i18n.t('labourRates.rateDialog.writtenOnce'))).toBeInTheDocument()
    await userEvent.type(
      within(dialog).getByRole('textbox', {
        name: (n) => n.startsWith(i18n.t('labourRates.rateDialog.amount', { entered: 'netto' })),
      }),
      '155',
    )
    await userEvent.click(within(dialog).getByRole('button', { name: i18n.t('common.save') }))
    await waitFor(() => expect(backend.calls.some((call: RecordedCall) => call.method === 'POST')).toBe(true))
    const post = backend.calls.find((call: RecordedCall) => call.method === 'POST')!
    expect(post.body).toEqual({ locationId: 'loc-1', validFrom: '2026-11-25', amount: '155.00', entered: 'net' })
  })

  it('lists the people of a category', async () => {
    install({ entered: 'net' })
    renderWithProviders(<LabourRatesPage />, { route: '/administration/workshop/labour-rates' })
    const card = await screen.findByRole('article', { name: 'Mechanik' })
    expect(within(card).getByText('Lea Meier')).toBeInTheDocument()
    expect(within(card).getByRole('button', { name: i18n.t('labourRates.members.remove', { name: 'Lea Meier' }) })).toBeInTheDocument()
  })

  it('a location with its own O16 enters its rate as that location says (ruling 175)', async () => {
    const backend = install({
      entered: null,
      locationEntered: 'gross',
      extra: [
        {
          method: 'POST',
          match: new RegExp(`${BASE.source}/labour-rate-categories/cat-1/rates$`),
          handler: () => CATEGORY,
        },
      ],
    })
    renderWithProviders(<LabourRatesPage />, { route: '/administration/workshop/labour-rates' })
    await ratesTable()
    // Only a location has O16: the page says rates go at those locations only.
    expect(screen.getByText(i18n.t('labourRates.settings.enteredAtLocationsOnly'))).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('labourRates.settings.enteredNotSet'))).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: i18n.t('labourRates.rates.add') }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('labourRates.rateDialog.title', { name: 'Mechanik' }) })
    await userEvent.type(
      within(dialog).getByRole('textbox', {
        name: (n) => n.startsWith(i18n.t('labourRates.rateDialog.amount', { entered: 'inkl. MWST' })),
      }),
      '162',
    )
    await userEvent.click(within(dialog).getByRole('button', { name: i18n.t('common.save') }))
    await waitFor(() => expect(backend.calls.some((call: RecordedCall) => call.method === 'POST')).toBe(true))
    expect(backend.calls.find((call: RecordedCall) => call.method === 'POST')!.body).toMatchObject({ entered: 'gross' })
  })

  it('renames a category with its version and withdraws a rate still to come with its version', async () => {
    const backend = install({
      entered: 'net',
      extra: [
        { method: 'PATCH', match: new RegExp(`${BASE.source}/labour-rate-categories/cat-1$`), handler: () => CATEGORY },
        { method: 'POST', match: new RegExp(`${BASE.source}/labour-rates/rate-2/withdraw$`), handler: () => CATEGORY },
      ],
    })
    renderWithProviders(<LabourRatesPage />, { route: '/administration/workshop/labour-rates' })
    const card = await screen.findByRole('article', { name: 'Mechanik' })
    await userEvent.click(within(card).getByRole('button', { name: i18n.t('labourRates.categories.edit') }))
    const edit = await screen.findByRole('dialog', { name: i18n.t('labourRates.categoryDialog.editTitle') })
    // The first «Name» field; the translations follow as «Name auf …».
    const [name] = within(edit).getAllByRole('textbox', { name: (n) => n.startsWith(i18n.t('labourRates.categoryDialog.name')) })
    await userEvent.clear(name)
    await userEvent.type(name, 'Mechanik und Elektrik')
    await userEvent.click(within(edit).getByRole('button', { name: i18n.t('common.save') }))
    await waitFor(() => expect(backend.calls.some((call: RecordedCall) => call.method === 'PATCH')).toBe(true))
    const patch = backend.calls.find((call: RecordedCall) => call.method === 'PATCH')!
    expect(patch.headers.get('If-Match')).toBe('1')
    expect(patch.body).toMatchObject({ name: 'Mechanik und Elektrik' })

    const scheduled = within(await ratesTable()).getByRole('row', { name: (n) => n.includes('01.12.2026') })
    await userEvent.click(within(scheduled).getByRole('button', { name: i18n.t('labourRates.withdraw.action') }))
    const confirm = await screen.findByRole('dialog', { name: i18n.t('labourRates.withdraw.rateTitle') })
    expect(within(confirm).getByText(i18n.t('labourRates.withdraw.rateBody'))).toBeInTheDocument()
    await userEvent.click(within(confirm).getByRole('button', { name: i18n.t('labourRates.withdraw.action') }))
    await waitFor(() =>
      expect(backend.calls.some((call: RecordedCall) => call.pathname.endsWith('/labour-rates/rate-2/withdraw'))).toBe(true),
    )
    const withdraw = backend.calls.find((call: RecordedCall) => call.pathname.endsWith('/labour-rates/rate-2/withdraw'))!
    expect(withdraw.headers.get('If-Match')).toBe('1')
  })

  it('removes a person from a category', async () => {
    const backend = install({
      entered: 'net',
      extra: [
        {
          method: 'DELETE',
          match: new RegExp(`${BASE.source}/labour-rate-categories/cat-1/members/user-9$`),
          handler: () => null,
        },
      ],
    })
    renderWithProviders(<LabourRatesPage />, { route: '/administration/workshop/labour-rates' })
    const card = await screen.findByRole('article', { name: 'Mechanik' })
    await userEvent.click(
      within(card).getByRole('button', { name: i18n.t('labourRates.members.remove', { name: 'Lea Meier' }) }),
    )
    await waitFor(() => expect(backend.calls.some((call: RecordedCall) => call.method === 'DELETE')).toBe(true))
  })

  it('enters an agreed rate for a contact picked from the search', async () => {
    const backend = install({
      entered: 'net',
      extra: [
        {
          method: 'GET',
          match: /^\/contacts$/,
          handler: () => ({
            items: [{ id: 'contact-7', contactNumber: 'K-1007', companyName: 'Helvetia Versicherungen AG' }],
            nextCursor: null,
          }),
        },
        { method: 'POST', match: new RegExp(`${BASE.source}/labour-rate-agreements$`), handler: () => ({}) },
      ],
    })
    renderWithProviders(<LabourRatesPage />, { route: '/administration/workshop/labour-rates' })
    await ratesTable()
    await userEvent.click(screen.getByRole('button', { name: i18n.t('labourRates.agreements.add') }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('labourRates.agreementDialog.title') })
    await userEvent.click(within(dialog).getByRole('button', { name: i18n.t('labourRates.agreementDialog.chooseContact') }))
    await userEvent.type(await screen.findByPlaceholderText(i18n.t('labourRates.agreementDialog.searchContact')), 'Helv')
    await userEvent.click(await screen.findByText('Helvetia Versicherungen AG'))
    const form = await screen.findByRole('dialog', { name: i18n.t('labourRates.agreementDialog.title') })
    await userEvent.type(
      within(form).getByRole('textbox', {
        name: (n) => n.startsWith(i18n.t('labourRates.rateDialog.amount', { entered: 'netto' })),
      }),
      '128',
    )
    await userEvent.click(within(form).getByRole('button', { name: i18n.t('common.save') }))
    await waitFor(() =>
      expect(backend.calls.some((call: RecordedCall) => call.method === 'POST' && call.pathname.endsWith('/labour-rate-agreements'))).toBe(true),
    )
    const post = backend.calls.find((call: RecordedCall) => call.method === 'POST')!
    expect(post.body).toEqual({
      contactId: 'contact-7',
      categoryId: 'cat-1',
      kind: 'rate',
      validFrom: '2026-11-25',
      amount: '128.00',
      entered: 'net',
    })
  })

  it('pages the agreements by cursor and asks for withdrawn ones too', async () => {
    const agreement = (id: string, contactLabel: string) => ({
      id,
      contactId: `contact-${id}`,
      contactLabel,
      categoryId: 'cat-1',
      kind: 'rate',
      validFrom: '2026-11-25',
      amount: '120.0000',
      entered: 'net',
      status: 'in_force',
      withdrawnAt: null,
      version: 1,
      createdAt: '2026-11-25T08:00:00Z',
    })
    const backend = install({
      entered: 'net',
      extra: [
        {
          method: 'GET',
          match: new RegExp(`${BASE.source}/labour-rate-agreements$`),
          handler: (request) =>
            request.params.get('cursor') === 'page-2'
              ? { today: '2026-11-25', items: [agreement('a2', 'Zweite AG')], nextCursor: null }
              : { today: '2026-11-25', items: [agreement('a1', 'Erste AG')], nextCursor: 'page-2' },
        },
      ],
    })
    renderWithProviders(<LabourRatesPage />, { route: '/administration/workshop/labour-rates' })
    expect(await screen.findByText('Erste AG')).toBeInTheDocument()
    expect(screen.queryByText('Zweite AG')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: i18n.t('labourRates.agreements.more') }))
    expect(await screen.findByText('Zweite AG')).toBeInTheDocument()
    const first = backend.calls.find((call: RecordedCall) => call.pathname.endsWith('/labour-rate-agreements'))!
    expect(first.params.get('includeWithdrawn')).toBe('true')
  })

  it('a row whose contact the API leaves out for Nexotec staff says so, the rest as for anyone (KAN-1705)', async () => {
    install({
      entered: 'net',
      extra: [
        {
          method: 'GET',
          match: new RegExp(`${BASE.source}/labour-rate-agreements$`),
          handler: () => ({
            today: '2026-11-25',
            items: [
              {
                id: 'a1',
                contactId: null,
                contactLabel: null,
                categoryId: 'cat-1',
                kind: 'rate',
                validFrom: '2026-11-25',
                amount: '120.0000',
                entered: 'net',
                status: 'in_force',
                withdrawnAt: null,
                setAsideAt: null,
                version: 1,
                createdAt: '2026-11-25T08:00:00Z',
              },
            ],
            nextCursor: null,
          }),
        },
      ],
    })
    renderWithProviders(<LabourRatesPage />, { route: '/administration/workshop/labour-rates' })
    const cell = await screen.findByText('Nur für den Betrieb sichtbar')
    const row = cell.closest('tr')!
    expect(within(row).getByText(i18n.t('labourRates.status.in_force'))).toBeInTheDocument()
  })

  it('withdrawing an agreed rate asks what becomes of a later end the API names (KAN-856)', async () => {
    const scheduled = {
      id: 'a1',
      contactId: 'contact-a1',
      contactLabel: 'Helvetia AG',
      categoryId: 'cat-1',
      kind: 'rate',
      validFrom: '2027-01-01',
      amount: '140.0000',
      entered: 'net',
      status: 'scheduled',
      withdrawnAt: null,
      setAsideAt: null,
      version: 3,
      createdAt: '2026-11-25T08:00:00Z',
    }
    const backend = install({
      entered: 'net',
      extra: [
        {
          method: 'GET',
          match: new RegExp(`${BASE.source}/labour-rate-agreements$`),
          handler: () => ({ today: '2026-11-25', items: [scheduled], nextCursor: null }),
        },
        {
          method: 'POST',
          match: new RegExp(`${BASE.source}/labour-rate-agreements/a1/withdraw$`),
          handler: (request) =>
            request.body && typeof request.body === 'object' && 'withdrawEnd' in request.body
              ? { ...scheduled, status: 'withdrawn', version: 4 }
              : status(409, {
                  error: {
                    code: 'conflict',
                    message: 'end follows',
                    details: {
                      reason: 'labour_rate_agreement_end_follows',
                      endId: 'a2',
                      endValidFrom: '2027-06-01',
                    },
                  },
                }),
        },
      ],
    })
    renderWithProviders(<LabourRatesPage />, { route: '/administration/workshop/labour-rates' })
    const row = (await screen.findByText('Helvetia AG')).closest('tr')!
    await userEvent.click(within(row).getByRole('button', { name: i18n.t('labourRates.withdraw.action') }))
    const confirm = await screen.findByRole('dialog', { name: i18n.t('labourRates.withdraw.agreementTitle') })
    const send = () => within(confirm).getByRole('button', { name: i18n.t('labourRates.withdraw.action') })
    // First try: no choice — the API names the end, the dialog asks, nothing is shown as a refusal.
    await userEvent.click(send())
    const keep = await within(confirm).findByRole('radio', {
      name: i18n.t('labourRates.withdraw.keepEnd', { date: '01.06.2027' }),
    })
    expect(within(confirm).queryByRole('alert')).toBeNull()
    const withdrawCalls = () => backend.callsTo(/\/labour-rate-agreements\/a1\/withdraw$/, 'POST')
    expect(withdrawCalls()).toHaveLength(1)
    // No answer chosen: the button stays live, says what is missing and sends nothing (UI/UX Forms).
    expect(send()).toBeEnabled()
    await userEvent.click(send())
    expect(await within(confirm).findByText(i18n.t('labourRates.withdraw.chooseEnd'))).toBeInTheDocument()
    expect(withdrawCalls()).toHaveLength(1)
    // «Ende mit zurückziehen»: sent with the choice and the rate's version.
    expect(keep).not.toBeChecked()
    await userEvent.click(within(confirm).getByRole('radio', { name: i18n.t('labourRates.withdraw.withdrawEnd') }))
    await userEvent.click(send())
    await waitFor(() => expect(withdrawCalls()).toHaveLength(2))
    const chosen = withdrawCalls()[1]
    expect(chosen.body).toEqual({ withdrawEnd: true, endId: 'a2' })
    expect(chosen.headers.get('If-Match')).toBe('3')
  })

  it('«Das Ende bleibt stehen» withdraws the rate alone, naming the end it keeps (KAN-856)', async () => {
    const scheduled = {
      id: 'a1',
      contactId: 'contact-a1',
      contactLabel: 'Helvetia AG',
      categoryId: 'cat-1',
      kind: 'rate',
      validFrom: '2027-01-01',
      amount: '140.0000',
      entered: 'net',
      status: 'scheduled',
      withdrawnAt: null,
      setAsideAt: null,
      version: 3,
      createdAt: '2026-11-25T08:00:00Z',
    }
    const backend = install({
      entered: 'net',
      extra: [
        {
          method: 'GET',
          match: new RegExp(`${BASE.source}/labour-rate-agreements$`),
          handler: () => ({ today: '2026-11-25', items: [scheduled], nextCursor: null }),
        },
        {
          method: 'POST',
          match: new RegExp(`${BASE.source}/labour-rate-agreements/a1/withdraw$`),
          handler: (request) =>
            request.body && typeof request.body === 'object' && 'withdrawEnd' in request.body
              ? { ...scheduled, status: 'withdrawn', version: 4 }
              : status(409, {
                  error: {
                    code: 'conflict',
                    message: 'end follows',
                    details: {
                      reason: 'labour_rate_agreement_end_follows',
                      endId: 'a2',
                      endValidFrom: '2027-06-01',
                    },
                  },
                }),
        },
      ],
    })
    renderWithProviders(<LabourRatesPage />, { route: '/administration/workshop/labour-rates' })
    const row = (await screen.findByText('Helvetia AG')).closest('tr')!
    await userEvent.click(within(row).getByRole('button', { name: i18n.t('labourRates.withdraw.action') }))
    const confirm = await screen.findByRole('dialog', { name: i18n.t('labourRates.withdraw.agreementTitle') })
    const send = () => within(confirm).getByRole('button', { name: i18n.t('labourRates.withdraw.action') })
    // First try: no choice — the API names the end, the dialog asks, nothing is shown as a refusal.
    await userEvent.click(send())
    const keep = await within(confirm).findByRole('radio', {
      name: i18n.t('labourRates.withdraw.keepEnd', { date: '01.06.2027' }),
    })
    expect(within(confirm).queryByRole('alert')).toBeNull()
    const withdrawCalls = () => backend.callsTo(/\/labour-rate-agreements\/a1\/withdraw$/, 'POST')
    expect(withdrawCalls()).toHaveLength(1)
    await userEvent.click(keep)
    await userEvent.click(send())
    await waitFor(() => expect(withdrawCalls()).toHaveLength(2))
    expect(withdrawCalls()[1].body).toEqual({ withdrawEnd: false, endId: 'a2' })
  })

  it('asked again about another end, the dialog names the new one and the choice starts over (KAN-856)', async () => {
    const scheduled = {
      id: 'a1',
      contactId: 'contact-a1',
      contactLabel: 'Helvetia AG',
      categoryId: 'cat-1',
      kind: 'rate',
      validFrom: '2027-01-01',
      amount: '140.0000',
      entered: 'net',
      status: 'scheduled',
      withdrawnAt: null,
      setAsideAt: null,
      version: 3,
      createdAt: '2026-11-25T08:00:00Z',
    }
    let answers = 0
    const backend = install({
      entered: 'net',
      extra: [
        {
          method: 'GET',
          match: new RegExp(`${BASE.source}/labour-rate-agreements$`),
          handler: () => ({ today: '2026-11-25', items: [scheduled], nextCursor: null }),
        },
        {
          method: 'POST',
          match: new RegExp(`${BASE.source}/labour-rate-agreements/a1/withdraw$`),
          handler: () => {
            answers += 1
            if (answers > 2) return { ...scheduled, status: 'withdrawn', version: 4 }
            const [endId, endValidFrom] = answers === 1 ? ['a2', '2027-06-01'] : ['a3', '2027-09-01']
            return status(409, {
              error: {
                code: 'conflict',
                message: 'end follows',
                details: { reason: 'labour_rate_agreement_end_follows', endId, endValidFrom },
              },
            })
          },
        },
      ],
    })
    renderWithProviders(<LabourRatesPage />, { route: '/administration/workshop/labour-rates' })
    const row = (await screen.findByText('Helvetia AG')).closest('tr')!
    await userEvent.click(within(row).getByRole('button', { name: i18n.t('labourRates.withdraw.action') }))
    const confirm = await screen.findByRole('dialog', { name: i18n.t('labourRates.withdraw.agreementTitle') })
    const send = () => within(confirm).getByRole('button', { name: i18n.t('labourRates.withdraw.action') })
    // First try: no choice — the API names the end, the dialog asks, nothing is shown as a refusal.
    await userEvent.click(send())
    const keep = await within(confirm).findByRole('radio', {
      name: i18n.t('labourRates.withdraw.keepEnd', { date: '01.06.2027' }),
    })
    expect(within(confirm).queryByRole('alert')).toBeNull()
    const withdrawCalls = () => backend.callsTo(/\/labour-rate-agreements\/a1\/withdraw$/, 'POST')
    expect(withdrawCalls()).toHaveLength(1)
    await userEvent.click(keep)
    await userEvent.click(send())
    // The June end was replaced meanwhile: the dialog now names September, nothing chosen.
    const september = await within(confirm).findByRole('radio', {
      name: i18n.t('labourRates.withdraw.keepEnd', { date: '01.09.2027' }),
    })
    expect(september).not.toBeChecked()
    expect(withdrawCalls()[1].body).toEqual({ withdrawEnd: false, endId: 'a2' })
    await userEvent.click(september)
    await userEvent.click(send())
    await waitFor(() => expect(withdrawCalls()).toHaveLength(3))
    expect(withdrawCalls()[2].body).toEqual({ withdrawEnd: false, endId: 'a3' })
  })

  it('an agreement cannot be saved without the Betrieb\'s O16 and the dialog says why', async () => {
    const backend = install({
      entered: null,
      locationEntered: 'gross',
      extra: [
        {
          method: 'GET',
          match: /^\/contacts$/,
          handler: () => ({
            items: [{ id: 'contact-7', contactNumber: 'K-1007', companyName: 'Helvetia Versicherungen AG' }],
            nextCursor: null,
          }),
        },
        {
          method: 'POST',
          match: new RegExp(`${BASE.source}/labour-rate-agreements$`),
          handler: () => ({ id: 'agr-1' }),
        },
      ],
    })
    renderWithProviders(<LabourRatesPage />, { route: '/administration/workshop/labour-rates' })
    await ratesTable()
    await userEvent.click(screen.getByRole('button', { name: i18n.t('labourRates.agreements.add') }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('labourRates.agreementDialog.title') })
    expect(within(dialog).getByText(i18n.t('labourRates.settings.enteredNotSet'))).toBeInTheDocument()
    // Everything else filled in — a contact, the category, a date, an amount — so only O16 holds Save back.
    await userEvent.click(within(dialog).getByRole('button', { name: i18n.t('labourRates.agreementDialog.chooseContact') }))
    await userEvent.type(await screen.findByPlaceholderText(i18n.t('labourRates.agreementDialog.searchContact')), 'Helv')
    await userEvent.click(await screen.findByText('Helvetia Versicherungen AG'))
    const form = await screen.findByRole('dialog', { name: i18n.t('labourRates.agreementDialog.title') })
    expect(within(form).getByText('Helvetia Versicherungen AG')).toBeInTheDocument()
    await userEvent.type(
      within(form).getByRole('textbox', { name: (n) => n.startsWith(i18n.t('labourRates.columns.amount')) }),
      '128',
    )
    // KAN-847: the save is never held back; without O16 it sends nothing (the notice says why).
    await userEvent.click(within(form).getByRole('button', { name: i18n.t('common.save') }))
    expect(backend.calls.some((call: RecordedCall) => call.method === 'POST')).toBe(false)
    // The end of an agreement needs no amount and no O16: then it is saved.
    await userEvent.click(within(form).getByText(i18n.t('labourRates.agreementDialog.kindEnd')))
    await userEvent.click(within(form).getByRole('button', { name: i18n.t('common.save') }))
    await waitFor(() => expect(backend.calls.some((call: RecordedCall) => call.method === 'POST')).toBe(true))
  })

  // KAN-847 — the save is never held back: each dialog says what is missing or wrong and sends nothing.
  it('a category without a name says so on save and sends nothing', async () => {
    const backend = install({ entered: 'net' })
    renderWithProviders(<LabourRatesPage />, { route: '/administration/workshop/labour-rates' })
    await ratesTable()
    await userEvent.click(screen.getByRole('button', { name: i18n.t('labourRates.categories.add') }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('labourRates.categoryDialog.createTitle') })
    await userEvent.click(within(dialog).getByRole('button', { name: i18n.t('common.save') }))
    expect(within(dialog).getByText(i18n.t('labourRates.missing.name'))).toBeInTheDocument()
    expect(backend.calls.some((call: RecordedCall) => call.method === 'POST')).toBe(false)
  })

  it('a rate without an amount, then with CHF 0.00, says what is wrong and sends nothing', async () => {
    const backend = install({ entered: 'net' })
    renderWithProviders(<LabourRatesPage />, { route: '/administration/workshop/labour-rates' })
    await ratesTable()
    await userEvent.click(screen.getByRole('button', { name: i18n.t('labourRates.rates.add') }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('labourRates.rateDialog.title', { name: 'Mechanik' }) })
    const save = within(dialog).getByRole('button', { name: i18n.t('common.save') })
    expect(save).toBeEnabled()
    await userEvent.click(save)
    expect(within(dialog).getByText(i18n.t('labourRates.missing.amount'))).toBeInTheDocument()
    await userEvent.type(
      within(dialog).getByRole('textbox', {
        name: (n) => n.startsWith(i18n.t('labourRates.rateDialog.amount', { entered: 'netto' })),
      }),
      '0',
    )
    expect(within(dialog).getByText(i18n.t('labourRates.missing.amountPositive'))).toBeInTheDocument()
    await userEvent.click(save)
    expect(backend.calls.some((call: RecordedCall) => call.method === 'POST')).toBe(false)
  })

  it('an agreement without a contact or an amount says so on save and sends nothing', async () => {
    const backend = install({ entered: 'net' })
    renderWithProviders(<LabourRatesPage />, { route: '/administration/workshop/labour-rates' })
    await ratesTable()
    await userEvent.click(screen.getByRole('button', { name: i18n.t('labourRates.agreements.add') }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('labourRates.agreementDialog.title') })
    await userEvent.click(within(dialog).getByRole('button', { name: i18n.t('common.save') }))
    expect(within(dialog).getByText(i18n.t('labourRates.missing.contact'))).toBeInTheDocument()
    expect(within(dialog).getByText(i18n.t('labourRates.missing.amount'))).toBeInTheDocument()
    expect(backend.calls.some((call: RecordedCall) => call.method === 'POST')).toBe(false)
  })

  // KAN-910 criterion 27 (D-A-48): the rows are Erweitert › Grundwerte's; here one line says them.
  it('shows the Grundwerte it depends on in one read-only line, with the way to change them', async () => {
    install({ entered: 'net', perHour: '10', unit: 'work_units', billingStep: '15' })
    renderWithProviders(<LabourRatesPage />, { route: '/administration/workshop/labour-rates' })
    const line = await hintLine()
    await waitFor(() =>
      expect(line).toHaveTextContent(
        /^Ansätze werden netto erfasst · 1 Stunde = 10 Arbeitswerte · verrechnet in Schritten von 15 Minuten ?Grundwerte ändern$/,
      ),
    )
    expect(within(line).getByRole('link', { name: 'Grundwerte ändern' })).toHaveAttribute('href', '/administration/advanced/base-values')
    expect(screen.queryByRole('table', { name: i18n.t('settings.tableLabel') })).not.toBeInTheDocument()
  })

  it('the line says what is not set, and that a location has its own', async () => {
    install({ entered: null, locationEntered: 'gross' })
    renderWithProviders(<LabourRatesPage />, { route: '/administration/workshop/labour-rates' })
    const line = await hintLine()
    // Without a time unit the store acts as hours; the billing step has no such value.
    await waitFor(() => expect(line).toHaveTextContent('Rundungsschritt der Zeit zum Verrechnen: nicht angegeben'))
    expect(line).toHaveTextContent('Arbeitszeit in Stunden')
    expect(line).not.toHaveTextContent('Arbeitswerte')
    expect(line).toHaveTextContent('einzelne Standorte haben eigene Werte')
  })

  it('the line leaves out the billing step when its area cannot be read', async () => {
    install({ entered: 'gross', extra: [{ method: 'GET', match: /\/setting-areas\/aftersales$/, handler: () => status(500) }] })
    renderWithProviders(<LabourRatesPage />, { route: '/administration/workshop/labour-rates' })
    const line = await hintLine()
    expect(line).toHaveTextContent(/^Ansätze werden inkl\. MWST erfasst · Arbeitszeit in Stunden ?Grundwerte ändern$/)
  })

  it('leads from «net or gross not set» to the Grundwerte (criterion 26)', async () => {
    install({ entered: null })
    renderWithProviders(<LabourRatesPage />, { route: '/administration/workshop/labour-rates' })
    await screen.findByText(i18n.t('labourRates.settings.enteredNotSet'))
    expect(screen.getByRole('link', { name: 'Zu den Grundwerten' })).toHaveAttribute('href', '/administration/advanced/base-values')
  })
})
