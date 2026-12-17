import { readdirSync, readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

// KAN-1181 (F9): the vehicle refusal `unrecognised_identifier` said «Werkscode» in English, where the
// configurator's own texts say «factory code». The German word stays a German word: no French,
// Italian or English text names it — their value of a `werkscode` key is the language's own term.

const LOCALES = join(dirname(fileURLToPath(import.meta.url)), 'locales')

function strings(node: unknown, path: string[] = []): Array<[string, string]> {
  if (typeof node === 'string') return [[path.join('.'), node]]
  if (node && typeof node === 'object') {
    return Object.entries(node as Record<string, unknown>).flatMap(([key, value]) => strings(value, [...path, key]))
  }
  return []
}

describe('«Werkscode» is German only (KAN-1181)', () => {
  for (const lang of ['fr', 'it', 'en'] as const) {
    it(`no ${lang} text says «Werkscode»`, () => {
      const found = readdirSync(join(LOCALES, lang))
        .filter((file) => file.endsWith('.json'))
        .flatMap((file) =>
          strings(JSON.parse(readFileSync(join(LOCALES, lang, file), 'utf8')))
            .filter(([, text]) => /werkscode/i.test(text))
            .map(([key]) => `${file}: ${key}`),
        )
      expect(found).toEqual([])
    })
  }

  it('the English refusal names the factory code as the configurator does', () => {
    const reasons = JSON.parse(readFileSync(join(LOCALES, 'en', 'apiRefusal.reasons.vehicle.json'), 'utf8')) as Record<string, string>
    expect(reasons.unrecognised_identifier).toContain('factory code')
  })
})
