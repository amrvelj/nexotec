/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

// KAN-946 (ADR-446): a grid that read each column's default visibility from the served
// `…/grid-schema` alone hid every unlocked column until it had answered. A schema field's
// `defaultVisible` is read in shared/grid/gridDefaults.ts only, which has the bundled copy to fall back
// on. A column's own `meta.defaultVisible` is something else and free to read.

const SRC = join(dirname(fileURLToPath(import.meta.url)), '..')
const HELPER = 'shared/grid/gridDefaults.ts'
const SCHEMA_READ = /(?<!\bmeta\??)(?<!\bmeta!)\??\.defaultVisible\b/

function sources(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) sources(full, out)
    else if (/\.tsx?$/.test(entry) && !/\.test\.tsx?$|\.d\.ts$/.test(entry)) out.push(full)
  }
  return out
}

describe('a grid’s default columns have one source', () => {
  it('the pattern tells a schema field from a column’s meta', () => {
    for (const read of ['(f) => [f.field, f.defaultVisible]', 'field?.defaultVisible ?? false', 'schema.fields[0].defaultVisible']) {
      expect(SCHEMA_READ.test(read), read).toBe(true)
    }
    for (const read of ['c.meta?.defaultVisible ?? true', 'column.meta.defaultVisible', 'meta: { defaultVisible: false }']) {
      expect(SCHEMA_READ.test(read), read).toBe(false)
    }
  })

  it('only shared/grid/gridDefaults.ts reads a schema field’s default visibility', () => {
    const readers = sources(SRC)
      .filter((file) => SCHEMA_READ.test(readFileSync(file, 'utf-8')))
      .map((file) => relative(SRC, file).replace(/\\/g, '/'))
    // Elsewhere: take it from `defaultVisibilityOf(gridSchema, '<the list endpoint>')`.
    expect(readers).toEqual([HELPER])
  })
})
