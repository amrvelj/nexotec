/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

// KAN-325 set one timeout for the whole project (vite.config.ts `testTimeout`):
// no describe or test sets its own, because a test that needs more is a test to
// profile, not a timeout to raise. KAN-1115 found the last three that did, two in
// ContactsListPage.columns.render.test.tsx (profiled) and one in
// supplierPartsSection.render.test.tsx (inside the project timeout). This
// guard keeps the rule true for both packages' tests: a numeric last argument
// closing a test body (`}, 60000)`) and a `timeout:` option are refused.

const HERE = dirname(fileURLToPath(import.meta.url))
const ROOTS = [join(HERE, '..'), join(HERE, '..', '..', '..', '..', 'packages', 'ui-kit', 'src')]
const TEST_FILE = /\.(test|spec)\.tsx?$/
/** This file names both forms in its own examples. */
const SELF = fileURLToPath(import.meta.url)

/** `}, 60000)` or `}, 60_000)` — the per-test timeout argument of it/test/describe. */
const TIMEOUT_ARGUMENT = /^\s*\}\s*,\s*\d[\d_]*\s*\)/
/** `{ timeout: 5000 }` — the options-object form. `vi.waitFor`/`waitFor` take a `timeout` too; those wait for a condition and are allowed. */
const TIMEOUT_OPTION = /\b(?:it|test|describe)(?:\.\w+)*\s*\([^)]*\{\s*timeout\s*:/

function testFiles(dir: string): string[] {
  const out: string[] = []
  for (const name of readdirSync(dir)) {
    if (name === 'node_modules') continue
    const path = join(dir, name)
    if (statSync(path).isDirectory()) out.push(...testFiles(path))
    else if (TEST_FILE.test(name) && path !== SELF) out.push(path)
  }
  return out
}

export function perTestTimeouts(source: string): number[] {
  const lines: number[] = []
  source.split('\n').forEach((line, index) => {
    if (TIMEOUT_ARGUMENT.test(line) || TIMEOUT_OPTION.test(line)) lines.push(index + 1)
  })
  return lines
}

describe('no test sets its own timeout (KAN-325, KAN-1115)', () => {
  it('reads both forms, and leaves a waitFor timeout alone', () => {
    expect(perTestTimeouts("  it('x', async () => {\n  }, 60000)\n")).toEqual([2])
    expect(perTestTimeouts('  }, 60_000) // headroom\n')).toEqual([1])
    expect(perTestTimeouts("it('x', { timeout: 5000 }, () => {})\n")).toEqual([1])
    expect(perTestTimeouts('await waitFor(() => expect(a).toBe(1), { timeout: 5000 })\n')).toEqual([])
    expect(perTestTimeouts("  })\n  it('y', () => {})\n")).toEqual([])
    // A helper's own closing brace mid-line is not a test's (LabourRatesPage: `slot({ … }, 1)`).
    expect(perTestTimeouts('  locations: [{ ...slot({ choice: x }, 1), id }],\n')).toEqual([])
  })

  it('no test file in the dms app or the UI kit sets one', () => {
    const offenders = ROOTS.flatMap((root) =>
      testFiles(root).flatMap((file) =>
        perTestTimeouts(readFileSync(file, 'utf8')).map((line) => `${relative(join(root, '..'), file)}:${line}`)
      )
    )
    expect(offenders).toEqual([])
  })
})
