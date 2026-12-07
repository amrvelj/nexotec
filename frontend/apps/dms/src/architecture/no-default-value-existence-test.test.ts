/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

// KAN-1026: `t(key, { defaultValue: '' })` is no test of whether a key has a
// text. `parseMissingKeyHandler` (i18n/index.ts) answers its marker
// «⚠ MISSING I18N KEY: …» for a key no bundle has, default or not, so such a
// test is always true and the generic fallback it guards is never shown. Ask
// `i18n.exists(key)` instead (HistoryTab.tsx, SettingsAreaPage.tsx).

const SRC_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')
const EMPTY_DEFAULT = /defaultValue:\s*(''|""|``)/

function sources(dir: string): string[] {
  const found: string[] = []
  for (const entry of readdirSync(dir)) {
    const path = join(dir, entry)
    if (statSync(path).isDirectory()) found.push(...sources(path))
    else if (/\.tsx?$/.test(entry) && !/\.test\.tsx?$/.test(entry) && !entry.endsWith('.d.ts')) found.push(path)
  }
  return found
}

describe('a translation is never tested for existence through an empty default (KAN-1026)', () => {
  it('no source asks t() with an empty defaultValue', () => {
    const offenders = sources(SRC_ROOT)
      .filter((path) => EMPTY_DEFAULT.test(readFileSync(path, 'utf8')))
      .map((path) => relative(SRC_ROOT, path))
    expect(offenders).toEqual([])
  })
})
