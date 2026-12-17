import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import gridSchemas from '../api/gridSchemas.json'
import type { GridSchemaRead } from '../api/types'
import { CONTACT_OWN_OPTIONS, buildContactFilterFields } from '../modules/contact/contactOptions'

// KAN-1181 (F8): on /contacts in German the app reported 30 missing translations — every
// `contactEnums.canton.*` and `contactEnums.language.*` key of the served schema (staging's
// missing-translation log, 2026-12-15). The grid shows its own canton and language lists there,
// but the schema's keys were looked up first and their missing text reported. Every key a served
// grid schema names has a text in all four languages, or its options are the grid's own and the
// key is never looked up.

const LOCALES = join(dirname(fileURLToPath(import.meta.url)), 'locales')
const LANGS = ['de', 'fr', 'it', 'en'] as const
const SCHEMAS = gridSchemas as unknown as Record<string, GridSchemaRead>
// The grids that bring their own option list for a served field, by list path.
const OWN_OPTIONS: Record<string, Readonly<Record<string, unknown>>> = { '/v1/contacts': CONTACT_OWN_OPTIONS }

const bundles = new Map<string, unknown>()
function hasText(lang: string, key: string): boolean {
  const [namespace, ...path] = key.split('.')
  const file = `${lang}/${namespace}`
  if (!bundles.has(file)) {
    try {
      bundles.set(file, JSON.parse(readFileSync(join(LOCALES, `${file}.json`), 'utf8')))
    } catch {
      bundles.set(file, undefined)
    }
  }
  let node = bundles.get(file)
  for (const part of path) node = node && typeof node === 'object' ? (node as Record<string, unknown>)[part] : undefined
  return typeof node === 'string'
}

describe('every label key of a served grid schema has a text (KAN-1181)', () => {
  for (const [listPath, schema] of Object.entries(SCHEMAS)) {
    it(`${listPath}`, () => {
      const own = OWN_OPTIONS[listPath] ?? {}
      const keys = schema.fields.flatMap((field) => [
        field.labelKey,
        ...(Object.hasOwn(own, field.field) ? [] : (field.options ?? []).map((option) => option.labelKey)),
      ])
      const missing = LANGS.flatMap((lang) => keys.filter((key) => !hasText(lang, key)).map((key) => `${lang}: ${key}`))
      expect(missing).toEqual([])
    })
  }
})

describe('the contacts grid never looks up the keys of its own option lists (KAN-1181)', () => {
  it('asks for no contactEnums.canton.* or contactEnums.language.* text', () => {
    const asked: string[] = []
    const fields = buildContactFilterFields(
      (key) => {
        asked.push(key)
        return key
      },
      SCHEMAS['/v1/contacts'],
      [],
      [],
    )
    expect(asked.filter((key) => /^contactEnums\.(canton|language)\./.test(key))).toEqual([])
    expect(fields.find((f) => f.id === 'addressCanton')?.options).toBe(CONTACT_OWN_OPTIONS.addressCanton)
    expect(fields.find((f) => f.id === 'language')?.options).toBe(CONTACT_OWN_OPTIONS.language)
  })
})
