/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

// KAN-1272 (nightly staging run, 2026-12-21): since KAN-1173 the workshop order page has two
// buttons named «Qualitätskontrolle» once the work is done — the record header's filled button (the
// due step) and the «Arbeit & Zeit» tab's own outlined one (WorkTab, `quality-check-open`). Five
// drives still pressed `main.getByRole('button', { name: 'Qualitätskontrolle' })`, which Playwright's
// strict mode refuses on two matches, so each stopped before the check and drove nothing after it.
//
// A drive presses one of them on purpose: the header's filled button
// (`[data-record-header] button[data-variant="filled"]`, its text asserted) or the tab's by its test
// id. This test refuses the ambiguous locator in any drive: a button found by the name alone, in
// any quoting, with or without `exact`, or by a pattern for the name.

const DRIVES = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'e2e-drives', 'drives')
const AMBIGUOUS = /getByRole\(\s*['"`]button['"`]\s*,\s*\{[^}]*name:\s*(['"`]Qualitätskontrolle['"`]|\/[^/]*Qualitätskontrolle[^/]*\/)/

describe('drives press one «Qualitätskontrolle» on purpose (KAN-1272)', () => {
  const files = readdirSync(DRIVES).filter((name) => name.endsWith('.drive.ts'))

  it('finds the drives', () => {
    expect(files.length).toBeGreaterThan(0)
  })

  it('no drive names the button by its label alone', () => {
    const offenders = files.filter((name) => AMBIGUOUS.test(readFileSync(join(DRIVES, name), 'utf8')))
    expect(offenders).toEqual([])
  })
})
