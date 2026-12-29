// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, within } from '@testing-library/react'
import i18n from '../../../../i18n'
import gridSchemas from '../../../../api/gridSchemas.json'
import type { StaffChangeRead } from '../../../../api/types'
import { installFakeBackend, status } from '../../../../test/fakeBackend'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { StaffChangesGrid } from './StaffChangesGrid'
import { staffChangeTexts } from './staffChangeText'

// KAN-914 criterion 19 (D-A-54) — «Änderungen durch Nexotec»: date, employee, what was entered or
// changed, the reason where one was given.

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

afterEach(() => {
  cleanup()
  window.localStorage.clear()
})

const SCHEMA = {
  method: 'GET' as const,
  match: /\/dealerships\/d-9\/staff-changes\/grid-schema$/,
  handler: () => gridSchemas['/v1/dealerships/{dealership_id}/staff-changes'],
}

function change(overrides: Partial<StaffChangeRead> = {}): StaffChangeRead {
  return {
    id: 'c-1',
    createdAt: '2026-12-03T08:15:00Z',
    staffUserId: 'staff-1',
    staffName: 'Petra Support',
    area: 'bank_accounts',
    kind: 'changed',
    subject: 'ZKB',
    subjectCode: null,
    changes: [{ field: 'iban', hasValues: true, before: 'CH9300762011623852957', after: 'CH5604835012345678009' }],
    reason: 'Auftrag vom 3.12.',
    ...overrides,
  }
}

const say = (entry: StaffChangeRead) => staffChangeTexts(i18n.t, i18n, entry, 'de-CH')

describe('«Änderungen durch Nexotec»', () => {
  it('lists when, who, where, what and why, newest first', async () => {
    const backend = installFakeBackend([
      SCHEMA,
      { method: 'GET', match: /\/dealerships\/d-9\/staff-changes$/, handler: () => ({ items: [change()], nextCursor: null, total: 1, totalIsEstimate: false }) },
    ])
    renderWithProviders(<StaffChangesGrid dealershipId="d-9" />)
    const grid = await screen.findByRole('table', { name: i18n.t('staffChanges.ariaLabel') })
    expect(await within(grid).findByText('Petra Support')).toBeInTheDocument()
    expect(within(grid).getByText(i18n.t('staffChanges.area.bank_accounts'))).toBeInTheDocument()
    expect(within(grid).getByText('ZKB')).toBeInTheDocument()
    expect(within(grid).getByText('IBAN: CH93 0076 2011 6238 5295 7 → CH56 0483 5012 3456 7800 9')).toBeInTheDocument()
    expect(within(grid).getByText('Auftrag vom 3.12.')).toBeInTheDocument()
    const reads = backend.callsTo(/\/staff-changes$/).filter((call) => call.params.get('limit') !== '1')
    expect(reads[0].params.get('sort')).toBe('createdAt:desc')
  })

  it('says whose list it is to anyone the API refuses', async () => {
    installFakeBackend([{ method: 'GET', match: /\/staff-changes/, handler: () => status(403, { error: { code: 'forbidden', message: 'no' } }) }])
    renderWithProviders(<StaffChangesGrid dealershipId="d-9" />)
    expect(await screen.findByText(i18n.t('staffChanges.forbidden.title'))).toBeInTheDocument()
  })
})

describe('what a write did, in words', () => {
  it('names a field whose value is a code or a list, and never shows the code', () => {
    const entry = change({
      changes: [
        { field: 'headerLayout', hasValues: true, before: 'logo_left', after: 'logo_right' },
        { field: 'footerColumns', hasValues: false, before: null, after: null },
      ],
    })
    expect(say(entry)).toEqual([i18n.t('staffChanges.fields.headerLayout'), i18n.t('staffChanges.fields.footerColumns')])
  })

  it('says a switch as yes or no, a day as a day and an amount in CHF', () => {
    const entry = change({
      area: 'labour_rates',
      changes: [
        { field: 'isActive', hasValues: true, before: true, after: false },
        { field: 'validFrom', hasValues: true, before: '2027-01-01', after: '2027-02-01' },
        { field: 'amount', hasValues: true, before: '140.00', after: '1150.00' },
        { field: 'label', hasValues: true, before: null, after: 'Hauptkonto' },
      ],
    })
    expect(say(entry).map((text) => text.replaceAll('\u00a0', ' '))).toEqual([
      'Aktiv: Ja → Nein',
      'Gültig ab: 01.01.2027 → 01.02.2027',
      expect.stringMatching(/^Betrag: CHF 140\.00 → CHF 1['’]150\.00$/),
      'Bezeichnung: leer → Hauptkonto',
    ])
  })

  it('says the times of a break, and names a field of that name that holds an instant without its value', () => {
    const entry = change({
      area: 'working_time',
      changes: [
        { field: 'startsAt', hasValues: true, before: '09:00', after: '09:10' },
        { field: 'endsAt', hasValues: true, before: '2027-01-04T08:00:00Z', after: '2027-01-04T09:00:00Z' },
        { field: 'countsAsWorkingTime', hasValues: true, before: false, after: true },
        { field: 'weekdays', hasValues: false, before: null, after: null },
      ],
    })
    expect(say(entry)).toEqual(['Von: 09:00 → 09:10', 'Bis', 'Zählt als Arbeitszeit: Nein → Ja', 'Wochentage'])
    expect(i18n.t('staffChanges.area.working_time')).toBe('Arbeitszeit')
  })

  it('a new record says what it holds, a removed one what it held, and neither lists what is empty', () => {
    const changes = [
      { field: 'bankName', hasValues: true, before: null, after: 'ZKB' },
      { field: 'bic', hasValues: true, before: null, after: null },
      { field: 'qrReferenceType', hasValues: true, before: null, after: 'non' },
    ]
    expect(say(change({ kind: 'created', changes }))).toEqual(['Bank: ZKB'])
    const held = [{ field: 'bankName', hasValues: true, before: 'ZKB', after: null }]
    expect(say(change({ kind: 'removed', changes: held }))).toEqual(['Bank: ZKB'])
  })

  it("says a stored value's choice by its label, and a field without a word as further details", () => {
    const key = 'labour_rates.time_unit'
    const [option] = Object.keys(i18n.t(`settings.keys.${key}.options`, { returnObjects: true }) as Record<string, string>)
    const setting = change({ area: 'settings', subjectCode: key, changes: [{ field: 'value', hasValues: true, before: null, after: option }] })
    expect(say(setting)).toEqual([`Wert: leer → ${i18n.t(`settings.keys.${key}.options.${option}`)}`])
    expect(say(change({ changes: [{ field: 'somethingNew', hasValues: true, before: 'a', after: 'b' }] }))).toEqual(['Weitere Angaben'])
  })
})

describe('the areas carry the names of their pages', () => {
  // The Betriebs-Admin goes from a line of the list to the page it is about, so both say the same.
  const PAGE_OF_AREA = {
    ai_prompts: 'shell.nav.aiTexts',
    business: 'shell.nav.business',
    integrations: 'shell.nav.integrations',
    labour_rates: 'workshopAdmin.tabs.labourRates',
    locations: 'shell.nav.locations',
    number_ranges: 'shell.nav.numberRanges',
    parts: 'workshopAdmin.tabs.parts',
    planner: 'workshopAdmin.tabs.plannerResources',
    publishing: 'shell.nav.publishing',
    service_catalogue: 'workshopAdmin.tabs.serviceCatalogue',
    sign_in: 'shell.nav.security',
    standard_texts: 'shell.nav.standardTexts',
    users: 'shell.nav.users',
  }

  it.each(['de', 'fr', 'it', 'en'])('in %s', async (language) => {
    await i18n.changeLanguage(language)
    const areas = Object.keys(PAGE_OF_AREA) as (keyof typeof PAGE_OF_AREA)[]
    expect(areas.map((area) => i18n.t(`staffChanges.area.${area}`))).toEqual(areas.map((area) => i18n.t(PAGE_OF_AREA[area])))
    expect(i18n.exists('workshopAdmin.tabs.parts')).toBe(true)
    await i18n.changeLanguage('de')
  })
})
