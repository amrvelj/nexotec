/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

// KAN-1241: a grid's filters URL parameter (ADR-056) has one reader,
// `shared/grid/filtersParam.ts::parseFiltersParam`. Twelve copies had grown, each
// free to treat a malformed or unknown predicate its own way (ADR-102). A file
// that casts parsed JSON to `FilterPredicate[]` is writing another one.

const SRC_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')
const SKIP_DIR_NAMES = new Set(['node_modules', 'dist', 'build', '.git'])
const THE_READER = 'shared/grid/filtersParam.ts'

function collectFiles(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    if (SKIP_DIR_NAMES.has(entry)) continue
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) collectFiles(full, out)
    else if (/\.tsx?$/.test(entry) && !/\.test\.tsx?$/.test(entry) && !entry.endsWith('.d.ts')) out.push(full)
  }
  return out
}

const A_COPY = [/as\s+FilterPredicate\[\]/, /function\s+\w*(?:parse\w*Filters?\w*|safeParseFilters)\s*\(/i]

describe('a filters URL parameter has one reader (KAN-1241)', () => {
  it('no file but shared/grid/filtersParam.ts parses filters out of a URL parameter', () => {
    const offenders = collectFiles(SRC_ROOT)
      .map((file) => relative(SRC_ROOT, file).split('\\').join('/'))
      .filter((file) => file !== THE_READER)
      .filter((file) => {
        const text = readFileSync(join(SRC_ROOT, file), 'utf8')
        return A_COPY.some((pattern) => pattern.test(text))
      })
    expect(offenders).toEqual([])
  })

  it('the reader itself is found where the guard expects it', () => {
    expect(readFileSync(join(SRC_ROOT, THE_READER), 'utf8')).toContain('export function parseFiltersParam')
  })
})
