/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts.
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

// KAN-914 (D-A-51, ADR-NEW-914): what only a Verwaltung screen shows is read by the Betriebs-Admin
// and staff alone. A work screen (every module but `admin`) is opened by people without that flag, so it never
// asks one of those routes — it would answer 403 (404 on the bank accounts) to a colleague while
// the screen's author, a manager, sees it work. What a work screen needs out of a closed row
// comes from a read of its own (`…/parts/price-entry`, `…/address-autocomplete`).

const MODULES = join(dirname(fileURLToPath(import.meta.url)), '..', 'modules')

/** The last address segment of every read the matrix gives to the Betriebs-Admin alone. */
const CLOSED =
  /\/(setting-areas|setting-values|setting-changes|settings|bank-accounts|publishing-profile|public-stock|branding|document-template|number-ranges|standard-texts|standard-text-previews|auth-config|ai-prompts|mail\/business-mailbox)\b/

/** The hook behind the settings store's screens. */
const STORE_HOOK = /components\/settings\/useSettings/

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === 'test' ? [] : sources(path)
    return /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : []
  })
}

const offends = (source: string): boolean => CLOSED.test(source) || STORE_HOOK.test(source)

describe('a work screen reads no administration endpoint (KAN-914)', () => {
  it('no file of a module but admin asks a closed route or the settings store', () => {
    const files = readdirSync(MODULES)
      .filter((module) => module !== 'admin')
      .flatMap((module) => sources(join(MODULES, module)))
    expect(files.length).toBeGreaterThan(100)
    expect(files.filter((file) => offends(readFileSync(file, 'utf8'))).map((file) => relative(MODULES, file))).toEqual([])
  })

  it('sees both forms', () => {
    expect(offends("import { useSettingArea } from '../../admin/components/settings/useSettings'")).toBe(true)
    expect(offends('api.get(`/dealerships/${id}/bank-accounts`)')).toBe(true)
    expect(offends('api.get(`/dealerships/${id}/parts/price-entry`)')).toBe(false)
  })
})
