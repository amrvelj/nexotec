import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

// KAN-1149: ruling 192's tick on an article («in the house, is not ordered») has one wording per
// language, in every namespace — Parts' wording, which the UI/UX Specification's glossary records.
// An article with the tick is by definition not kept in stock, so the French never says «stock»
// for it. A new string that names the tick as a label joins the list.

const LOCALES = join(dirname(fileURLToPath(import.meta.url)), 'locales')
const LANGS = ['de', 'fr', 'it', 'en'] as const

// The canonical label: the article's own field in Parts.
const CANONICAL: [bundle: string, key: string] = ['parts', 'article.inHouse']

const NAMES_THE_TICK: Array<[bundle: string, key: string]> = [
  ['parts', 'articles.columns.inHouse'],
  ['parts', 'dialog.inHouse'],
  ['serviceOrder', 'articleDialog.inHouse'],
]

function text(lang: string, bundle: string, key: string): string {
  let node: unknown = JSON.parse(readFileSync(join(LOCALES, lang, `${bundle}.json`), 'utf8'))
  for (const part of key.split('.')) node = (node as Record<string, unknown>)[part]
  if (typeof node !== 'string') throw new Error(`${lang}/${bundle}.json has no string at ${key}`)
  return node
}

describe('the in-house tick is worded one way per language (KAN-1149)', () => {
  for (const lang of LANGS) {
    const canonical = text(lang, ...CANONICAL)
    for (const [bundle, key] of NAMES_THE_TICK) {
      it(`${lang}/${bundle}.json ${key} reads as Parts' label`, () => {
        expect(text(lang, bundle, key)).toBe(canonical)
      })
    }
  }

  it('the French label never says the article is in stock', () => {
    for (const [bundle, key] of [CANONICAL, ...NAMES_THE_TICK]) {
      expect(text('fr', bundle, key)).not.toMatch(/\bstock\b/i)
    }
  })
})
