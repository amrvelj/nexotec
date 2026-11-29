import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { NO_SHOW_REFUSAL_KEYS } from './serviceOrderRowMenu'

// KAN-865: the row menu's «Nicht erschienen» reason is an enum in the API schema
// (`NoShowMenuRefusal`). `NO_SHOW_REFUSAL_KEYS` is a Record over it, so the compiler holds the list
// to the server's values; this holds each key to a non-empty string in the four bundles.

const LOCALES = join(dirname(fileURLToPath(import.meta.url)), '../../../i18n/locales')
const LANGUAGES = ['de', 'fr', 'it', 'en'] as const

function lookup(bundle: Record<string, unknown>, path: string): unknown {
  return path.split('.').reduce<unknown>((node, part) => (node && typeof node === 'object' ? (node as Record<string, unknown>)[part] : undefined), bundle)
}

describe('the «Nicht erschienen» refusals have their bundle keys (KAN-865)', () => {
  it('lists the five reasons the server answers', () => {
    expect(Object.keys(NO_SHOW_REFUSAL_KEYS).sort()).toEqual([
      'service_order_frozen',
      'service_order_no_show_already_marked',
      'service_order_no_show_car_here',
      'service_order_no_show_no_appointment',
      'service_order_no_show_too_early',
    ])
  })

  for (const language of LANGUAGES) {
    it(`translates each one in ${language}`, () => {
      const bundle = JSON.parse(readFileSync(join(LOCALES, language, 'serviceOrder.json'), 'utf8')) as Record<string, unknown>
      for (const key of Object.values(NO_SHOW_REFUSAL_KEYS)) {
        const text = lookup(bundle, key.replace(/^serviceOrder\./, ''))
        expect(typeof text === 'string' && text.length > 0, `${language}: ${key}`).toBe(true)
      }
    })
  }
})
