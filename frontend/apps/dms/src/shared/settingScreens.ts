import { ADVANCED_MENU } from './administrationMenus'

/**
 * Which screen shows a stored setting (KAN-910 criteria 26 to 29, D-A-48, ADR-NEW-910): each once, on the
 * page of the application it belongs to — «Grundwerte» for the values several screens read,
 * Verwaltung › Werkstatt › Teile for the parts warehouse's. Both pages ask this table for their
 * rows, and the address the setup checklist links an area to resolves through it.
 *
 * A setting the API declares joins here with its screen, under its area and its name (the key is
 * `area.name`): `tests/test_declared_settings_have_labels.py` fails on one that is missing or no
 * longer declared, `architecture/setting-screens.test.ts` on a screen that shows a row beside it.
 * The order is the order of the rows.
 */
export const BASE_VALUES_PATH = '/administration/advanced/base-values'
export const PARTS_SETTINGS_PATH = '/administration/workshop/parts'

export interface SettingScreen {
  screen: string
  area: string
  names: readonly string[]
}

export const SETTING_SCREENS: readonly SettingScreen[] = [
  { screen: BASE_VALUES_PATH, area: 'labour_rates', names: ['time_unit', 'work_units_per_hour', 'rates_entered'] },
  { screen: BASE_VALUES_PATH, area: 'aftersales', names: ['billing_step_minutes'] },
  { screen: BASE_VALUES_PATH, area: 'planning', names: ['grid_minutes', 'slot_minutes'] },
  {
    screen: PARTS_SETTINGS_PATH,
    area: 'parts',
    names: [
      'cancellation_unanswered_hours',
      'date_ahead_days',
      'far_above_factor',
      'list_price_old_months',
      'not_fitted_days',
      'order_shelf_name',
      'prices_entered',
    ],
  },
]

/** The settings a screen shows, in the order of its rows; `area` narrows them to one area. */
export const settingKeysOn = (screen: string, area?: string): string[] =>
  SETTING_SCREENS.filter((row) => row.screen === screen && (area === undefined || row.area === area)).flatMap((row) =>
    row.names.map((name) => `${row.area}.${name}`),
  )

/** The areas a screen shows settings of, in the order of its rows. */
export const settingAreasOn = (screen: string): string[] => [
  ...new Set(SETTING_SCREENS.filter((row) => row.screen === screen).map((row) => row.area)),
]

/** The screen that shows an area's settings; «Erweitert» for one this bundle does not know. */
export const settingAreaPath = (area: string): string =>
  SETTING_SCREENS.find((row) => row.area === area)?.screen ?? ADVANCED_MENU.path

/** Where a link of the setup checklist leads: the settings address to its screen, any other as it is. */
export function checklistLinkPath(link: string): string {
  const area = /^\/administration\/settings\/([^/?#]+)/.exec(link)?.[1]
  return area === undefined ? link : settingAreaPath(area)
}
