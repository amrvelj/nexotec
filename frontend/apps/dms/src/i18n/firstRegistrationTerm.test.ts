import { readdirSync, readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

// KAN-949 (Anto, 2026-12-09, 1A): a car's first registration is «Erstinverkehrsetzung» on every
// German screen — the official Swiss term (Fahrzeugausweis, field 36) and auto-i-dat's word. The
// app had said «Erstzulassung» on the stock detail, the Vehicle 360 and the valuation detail, and
// «Erstinverkehrsetzung» in the configurator and the refusals: one date, two names.

const GERMAN = join(dirname(fileURLToPath(import.meta.url)), 'locales', 'de')

describe('one German word for the first registration (KAN-949)', () => {
  it('no German string says «Erstzulassung»', () => {
    const offenders = readdirSync(GERMAN)
      .filter((file) => file.endsWith('.json'))
      .flatMap((file) =>
        readFileSync(join(GERMAN, file), 'utf8')
          .split('\n')
          .filter((line) => /Erstzulassung/i.test(line))
          .map((line) => `${file}: ${line.trim()}`),
      )
    expect(offenders).toEqual([])
  })
})
