/// <reference types="node" />
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

// KAN-1110 (follow-up of KAN-1107): react-router's `setSearchParams` builds on
// the params of the last render, so a second write in the same handler (a
// saved view's sort, then its filters; a tab, then a dialog) drops the first.
// Every screen in `src/modules` and `src/pages` writes its URL (ADR-056)
// through `shared/useSearchParamsPatch`, whose writes compose. A screen may
// still *read* `useSearchParams()`; it may not take its setter.

const SRC = join(dirname(fileURLToPath(import.meta.url)), '..')
const SCANNED = ['modules', 'pages']

// Two writers that are not patches, by design:
// - TranslationsPage replaces the whole URL: choosing another translation
//   source drops the previous source's own filters (its comment).
// - PlannerDayPage pushes a history entry per day or location (`go`), so Back
//   steps through the days looked at; the patch hook only replaces. It writes
//   once per handler.
const ALLOWED = new Set(['pages/TranslationsPage.tsx', 'modules/planning/pages/PlannerDayPage.tsx'])

// `const [params, setParams] = useSearchParams(...)`: the setter is taken.
const SETTER_TAKEN = /\[\s*\w+\s*,\s*\w+\s*\]\s*=\s*useSearchParams\s*\(/

function collect(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) collect(full, out)
    else if (/\.tsx?$/.test(entry) && !/\.test\.tsx?$/.test(entry)) out.push(full)
  }
  return out
}

describe('URL writes compose (KAN-1110)', () => {
  it('no screen takes the setter of useSearchParams: it writes through useSearchParamsPatch', () => {
    const offenders = SCANNED.flatMap((dir) => collect(join(SRC, dir)))
      .map((file) => relative(SRC, file).split('\\').join('/'))
      .filter((file) => !ALLOWED.has(file))
      .filter((file) => SETTER_TAKEN.test(readFileSync(join(SRC, file), 'utf8')))
    expect(offenders).toEqual([])
  })

  it('the pattern catches the setter it is meant to refuse', () => {
    expect(SETTER_TAKEN.test('const [searchParams, setSearchParams] = useSearchParams()')).toBe(true)
    expect(SETTER_TAKEN.test('const [searchParams] = useSearchParams()')).toBe(false)
    expect(SETTER_TAKEN.test('const [searchParams, patch] = useSearchParamsPatch()')).toBe(false)
  })
})
