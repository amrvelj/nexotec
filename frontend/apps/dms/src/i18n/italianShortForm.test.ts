import { describe, expect, it as test } from 'vitest'
import it from './locales/it'

// KAN-1108 (Anto, 2026-12-15, option A): Italian buttons, menu items, links and search fields
// use the short imperative — «Salva», «Annulla», «Modifica l'articolo», «Accedi», «Cerca
// contatto…» — never the infinitive («Salvare», «Modificare l'articolo») and never the Lei
// form on a search field («Cerchi fornitore…»). Sentences keep «Lei» (KAN-1077); a yes/no
// question may stay in the infinitive («Eliminare «…»?»).
//
// A value cannot say whether it is a button or a sentence, so the guard reads every Italian
// value: one whose first word is an infinitive is refused unless it asks a question, and the
// few nouns that end like an infinitive are named below. A full sentence telling the user what to
// do is Lei («Cerchi il contatto … .», «Scelga …»), so it starts with no infinitive either.

type LocaleTree = { [key: string]: string | LocaleTree }

function flatten(tree: LocaleTree, prefix = ''): [string, string][] {
  return Object.entries(tree).flatMap(([key, value]) => {
    const path = prefix ? `${prefix}.${key}` : key
    return typeof value === 'string' ? [[path, value] as [string, string]] : flatten(value, path)
  })
}

// Words that end in -are/-ere/-ire and are no infinitive at the start of a label.
const NOT_AN_INFINITIVE = new Set([
  'Cellulare', // the mobile phone
  'Compare', // «appears on …», a hint's third person
  'Genere', // gender; the kind of vehicle
  'Software',
  'Titolare', // the holder
])

// Column headers that name what the column holds by an infinitive phrase, not an action: the
// supplier's order cut-off («Ordinare entro») and the colleague a leaver's work goes to («Passare a»).
const HEADERS_IN_THE_INFINITIVE = new Set(['Ordinare entro', 'Passare a'])

const INFINITIVE = /^[A-ZÀ-Ý][a-zà-ÿ]*(?:are|ere|ire)(?:[a-z]{0,4})?$/

function firstWord(value: string): string {
  return value.match(/^[A-Za-zÀ-ÿ]+/)?.[0] ?? ''
}

const VALUES = flatten(it as LocaleTree)

describe('Italian short form (KAN-1108)', () => {
  test('reads the bundle (else it guards nothing)', () => {
    expect(VALUES.length).toBeGreaterThan(1000)
  })

  test('no label starts with an infinitive; a yes/no question may', () => {
    const infinitive = VALUES.filter(([, value]) => {
      const word = firstWord(value)
      return (
        INFINITIVE.test(word) &&
        /(?:are|ere|ire)$/.test(word) &&
        !NOT_AN_INFINITIVE.has(word) &&
        !HEADERS_IN_THE_INFINITIVE.has(value) &&
        !value.includes('?')
      )
    })
    expect(infinitive.map(([key, value]) => `${key}: ${value}`)).toEqual([])
  })

  test('a second verb follows the first: «Comprimi o espandi», never «Comprimi o espandere»', () => {
    const NOUNS = new Set([...NOT_AN_INFINITIVE].map((word) => word.toLowerCase()))
    const mixed = VALUES.filter(([, value]) => {
      // A label only (no closing full stop): a sentence may use an infinitive («serve a inviare e pianificare»).
      if (value.includes('?') || /[.!]$/.test(value.trim()) || INFINITIVE.test(firstWord(value))) return false
      return [...value.matchAll(/\b(?:o|e|oppure|poi)\s+([a-zà-ÿ]+(?:are|ere|ire))\b/g)].some(([, word]) => !NOUNS.has(word))
    })
    expect(mixed.map(([key, value]) => `${key}: ${value}`)).toEqual([])
  })

  test('a sentence quotes a button or menu item as it reads: «Correggi il VIN», never «Correggere il VIN»', () => {
    // A quoted label («…») or a menu path's step (› …) starting with an infinitive names a label that
    // reads otherwise; a quoted question («Chiudere l'azienda?») is a dialog's title and may.
    const quoted = VALUES.filter(([, value]) =>
      [...value.matchAll(/(?:«|› )([A-ZÀ-Ý][a-zà-ÿ]*(?:are|ere|ire))\b([^»]*)/g)].some(
        ([, word, rest]) =>
          !NOT_AN_INFINITIVE.has(word) && !HEADERS_IN_THE_INFINITIVE.has(`${word}${rest}`) && !rest.trimEnd().endsWith('?'),
      ),
    )
    expect(quoted.map(([key, value]) => `${key}: ${value}`)).toEqual([])
  })

  test('a search field says «Cerca …», never the Lei «Cerchi …»', () => {
    // A label (no closing full stop); an instruction sentence keeps Lei («Cerchi il contatto … .»).
    const lei = VALUES.filter(([, value]) => value.startsWith('Cerchi ') && !/[.!?]$/.test(value.trim()))
    expect(lei.map(([key, value]) => `${key}: ${value}`)).toEqual([])
  })

  test('the infinitive still found in a yes/no question', () => {
    // The allowance above is used: a confirmation asks in the infinitive (KAN-1077).
    expect(VALUES.some(([, value]) => value.startsWith('Eliminare ') && value.includes('?'))).toBe(true)
  })
})
