// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { screen, within } from '@testing-library/react'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeRoute } from '../../../../test/fakeBackend'
import { BaseValuesPage } from './BaseValuesPage'

// KAN-910 criterion 26 (D-A-48): Erweitert › Grundwerte shows the six values several screens
// depend on, from three areas of the settings store, and no other setting of those areas.
// Editing, history and restore are the rows' own (modules/admin/components/settings/SettingRows).

const setting = (key: string, extra: Record<string, unknown> = {}) => ({
  declaration: {
    key, area: key.split('.')[0], module: 'aftersales', kind: 'number', whenNotSet: 'quiet', actsAs: null, minimum: null,
    maximum: null, decimals: 0, unit: null, choices: [], checklistItem: false, checklistBlocks: null, choiceRequires: [],
    divides: null, multipleOf: null, ...extra,
  },
  dealership: { locationId: null, isSet: false, value: null, version: 0, changedAt: null, changedBy: null, fitsDeclaration: true },
  locations: [],
})

const AREAS: Record<string, ReturnType<typeof setting>[]> = {
  labour_rates: [
    setting('labour_rates.rates_entered', { kind: 'choice', choices: ['net', 'gross'] }),
    setting('labour_rates.time_unit', { kind: 'choice', choices: ['hours', 'work_units'] }),
    setting('labour_rates.work_units_per_hour'),
  ],
  // The workshop order's area holds more than the billing step: this screen shows that one.
  aftersales: [setting('aftersales.billing_step_minutes'), setting('aftersales.of_a_later_release')],
  planning: [setting('planning.grid_minutes'), setting('planning.slot_minutes')],
}

const area = (name: string, handler: FakeRoute['handler']): FakeRoute => ({
  method: 'GET',
  match: new RegExp(`/dealerships/dealership-1/setting-areas/${name}$`),
  handler,
})

function renderPage({ canWrite = true, extra = [] as FakeRoute[] } = {}) {
  installFakeBackend([
    ...extra,
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'user-1', firstName: 'Anna', lastName: 'Muster', email: 'anna@example.ch', accessRoles: ['sales'] },
        activeDealership: { id: 'dealership-1', legalName: 'Garage Nord AG', status: 'active' },
        memberships: [{ id: 'dealership-1', legalName: 'Garage Nord AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: canWrite ? ALL_GATED_CAPABILITIES : [],
        isActiveDealershipManager: canWrite,
      }),
    },
    ...Object.entries(AREAS).map(([name, settings]) => area(name, () => ({ area: name, showsLocations: false, locations: [], settings }))),
  ])
  renderWithProviders(<BaseValuesPage />, { route: '/administration/advanced/base-values' })
}

const block = (name: string) => screen.findByRole('region', { name })
const label = (key: string) => i18n.t(`settings.keys.${key}.label`)

describe('Erweitert › Grundwerte (KAN-910 criterion 26)', () => {
  it('shows the six values in one block per area, and nothing else of those areas', async () => {
    renderPage()
    for (const [name, keys] of [
      ['Stundenansätze', ['labour_rates.rates_entered', 'labour_rates.time_unit', 'labour_rates.work_units_per_hour']],
      [i18n.t('settings.areas.aftersales'), ['aftersales.billing_step_minutes']],
      [i18n.t('settings.areas.planning'), ['planning.grid_minutes', 'planning.slot_minutes']],
    ] as const) {
      const table = await within(await block(name)).findByRole('table')
      for (const key of keys) expect(within(table).getByText(label(key))).toBeInTheDocument()
      expect(within(table).getAllByRole('row')).toHaveLength(keys.length + 1)
    }
    expect(screen.getAllByRole('table')).toHaveLength(3)
    expect(screen.queryByText(i18n.t('settings.readOnly'))).not.toBeInTheDocument()
  })

  it('says who changes them to a reader without the write right', async () => {
    renderPage({ canWrite: false })
    expect(await screen.findByText(i18n.t('settings.readOnly'))).toBeInTheDocument()
  })

  it('one area that fails says so in its block and leaves the others', async () => {
    renderPage({
      extra: [area('planning', () => status(500)), area('aftersales', () => status(404, { error: { code: 'not_found', message: 'Not found.', details: null } }))],
    })
    expect(await within(await block(i18n.t('settings.areas.planning'))).findByRole('alert')).toHaveTextContent(i18n.t('settings.loadError'))
    expect(await within(await block(i18n.t('settings.areas.aftersales'))).findByText(i18n.t('settings.areaNotFound'))).toBeInTheDocument()
    expect(await within(await block('Stundenansätze')).findByRole('table')).toBeInTheDocument()
  })
})
