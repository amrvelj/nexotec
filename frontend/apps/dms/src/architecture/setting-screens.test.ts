/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts.
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { BASE_VALUES_PATH, PARTS_SETTINGS_PATH, SETTING_SCREENS, settingAreaPath, settingKeysOn } from '../shared/settingScreens'
import { ADMINISTRATION_MENUS, ADVANCED_MENU, ADVANCED_SECTIONS, administrationTabPath, advancedSectionPath } from '../shared/administrationMenus'

// KAN-910 criteria 26 to 29 (D-A-48): a stored setting is shown on one screen, and
// `shared/settingScreens.ts` says which. The other half — every setting the API declares is
// in this map, and no other — reads the declarations: `tests/test_declared_settings_have_labels.py`.

const SRC = join(dirname(fileURLToPath(import.meta.url)), '..')
const read = (path: string) => readFileSync(join(SRC, path), 'utf8')
const app = read('App.tsx')

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === 'test' || name === 'architecture' ? [] : sources(path)
    return /\.tsx$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : []
  })
}

/** The screens that show settings, and the page file each is. */
const PAGE_OF: Record<string, string> = {
  [BASE_VALUES_PATH]: 'modules/admin/pages/administration/BaseValuesPage.tsx',
  [PARTS_SETTINGS_PATH]: 'modules/admin/pages/workshop/PartsSettingsPage.tsx',
}

describe('which screen shows a stored setting (KAN-910 criterion 29)', () => {
  it('is a tab or a section of «Verwaltung»', () => {
    const pages = new Set([
      ...ADMINISTRATION_MENUS.flatMap((menu) => menu.tabs.map((tab) => administrationTabPath(menu, tab))),
      ...ADVANCED_SECTIONS.map(advancedSectionPath),
    ])
    const screens = [...new Set(SETTING_SCREENS.map((row) => row.screen))]
    expect(screens.sort()).toEqual(Object.keys(PAGE_OF).sort())
    expect(screens.filter((screen) => !pages.has(screen))).toEqual([])
  })

  it('«Grundwerte» holds the six values several screens read (criterion 26)', () => {
    expect(settingKeysOn(BASE_VALUES_PATH)).toEqual([
      'labour_rates.time_unit',
      'labour_rates.work_units_per_hour',
      'labour_rates.rates_entered',
      'aftersales.billing_step_minutes',
      'planning.grid_minutes',
      'planning.slot_minutes',
    ])
  })

  it('no other screen shows a setting row, and each of these asks the map which', () => {
    const showing = sources(SRC)
      .filter((path) => /<SettingRows\b/.test(readFileSync(path, 'utf8')))
      .map((path) => relative(SRC, path))
    expect(showing.sort()).toEqual(Object.values(PAGE_OF).sort())
    for (const page of showing) expect(read(page), page).toMatch(/settingKeysOn\((BASE_VALUES_PATH|PARTS_SETTINGS_PATH)/)
  })
})

describe('the address the setup checklist links to, /administration/settings/<area>', () => {
  it('leads to the screen that shows the area', () => {
    const areas = [...new Set(SETTING_SCREENS.map((row) => row.area))]
    expect(Object.fromEntries(areas.map((area) => [area, settingAreaPath(area)]))).toEqual({
      labour_rates: BASE_VALUES_PATH,
      aftersales: BASE_VALUES_PATH,
      planning: BASE_VALUES_PATH,
      parts: PARTS_SETTINGS_PATH,
    })
  })

  it('names every setting once', () => {
    const keys = SETTING_SCREENS.flatMap((row) => row.names.map((name) => `${row.area}.${name}`))
    expect(keys.filter((key, i) => keys.indexOf(key) !== i)).toEqual([])
  })

  it('leads to «Erweitert» for an area no screen of this bundle shows', () => {
    expect(settingAreaPath('unknown')).toBe(ADVANCED_MENU.path)
    expect(settingAreaPath('constructor')).toBe(ADVANCED_MENU.path)
  })

  it('is answered by that map in App.tsx, and the generic screens are gone (criterion 28)', () => {
    expect(app).toContain('<Route path="/administration/settings/:area" element={<SettingsAreaAddress />} />')
    expect(read('shared/routes/SettingsAreaAddress.tsx')).toContain('settingAreaPath(')
    expect(app).not.toMatch(/SettingsIndexPage|SettingsAreaPage/)
    expect(app.match(/path="\/administration\/settings\/[^"]*"/g)).toEqual(['path="/administration/settings/:area"'])
  })
})
