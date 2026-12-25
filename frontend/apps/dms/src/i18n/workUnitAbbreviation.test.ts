import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

// KAN-1367: one package's labour time read «9 WU» in Verwaltung › Servicekatalog and «9 AW» once it stood on an
// English workshop order — the order's bundle kept the German abbreviation. One word for a work unit per
// language: the catalogue's short unit is the order's, and no bundle that speaks of work units uses another
// language's abbreviation.

const LANGUAGES = ['de', 'fr', 'it', 'en'] as const
const NAMESPACES = ['serviceCatalogue', 'serviceOrder', 'settings'] as const

type Bundle = Record<string, unknown>
const bundle = (lng: string, ns: string): Bundle =>
  JSON.parse(readFileSync(new URL(`./locales/${lng}/${ns}.json`, import.meta.url), 'utf8')) as Bundle

function strings(node: unknown): string[] {
  if (typeof node === 'string') return [node]
  if (node && typeof node === 'object') return Object.values(node).flatMap(strings)
  return []
}

const short = (lng: string) => (bundle(lng, 'serviceCatalogue').unitShort as Record<string, string>).work_units

describe('a work unit has one abbreviation per language (KAN-1367)', () => {
  it.each(LANGUAGES)('%s: the service catalogue and the workshop order name it alike', (lng) => {
    expect((bundle(lng, 'serviceOrder').timeUnit as Record<string, string>).work_units).toBe(short(lng))
  })

  it('every language has its own abbreviation', () => {
    expect(new Set(LANGUAGES.map(short)).size).toBe(LANGUAGES.length)
  })

  it.each(LANGUAGES)('%s: no bundle that speaks of work units uses another language\'s abbreviation', (lng) => {
    const others = LANGUAGES.filter((other) => other !== lng).map(short)
    for (const ns of NAMESPACES) {
      for (const text of strings(bundle(lng, ns))) {
        for (const other of others) expect(text, `${lng}/${ns}: «${text}»`).not.toMatch(new RegExp(`\\b${other}\\b`))
      }
    }
  })
})
