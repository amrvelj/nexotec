import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

// KAN-1253: one setting, the payment terms, followed from the contact to the workshop order's
// «Verrechnung» and on to the handover dialog, had three German names there: «Zahlungskonditionen»
// on the contact, «Zahlungsbedingungen» on the order, «Zahlungskondition» at the handover. It is
// «Zahlungsbedingungen» everywhere — the word the order, its history, the Kreditsperre refusal and
// the platform's standard texts already use — and the plural in FR and IT too.

const LOCALES = join(dirname(fileURLToPath(import.meta.url)), 'locales')

const WORD: Record<string, string> = {
  de: 'Zahlungsbedingungen',
  fr: 'Conditions de paiement',
  it: 'Condizioni di pagamento',
  en: 'Payment terms',
}

// The three labels the ticket names: the contact's page and list, and the handover dialog.
const LABELS: [file: string, path: string[]][] = [
  ['contactDetail.json', ['overview', 'fields', 'paymentTerms']],
  ['contactsList.json', ['columns', 'paymentTerms']],
  ['serviceOrder.json', ['handover', 'paymentTerms']],
  ['serviceOrderBilling.json', ['terms', 'label']],
]

function at(node: unknown, path: string[]): unknown {
  return path.reduce<unknown>((n, key) => (n !== null && typeof n === 'object' ? (n as Record<string, unknown>)[key] : undefined), node)
}

describe('one word for the payment terms (KAN-1253)', () => {
  for (const [language, word] of Object.entries(WORD)) {
    it(`${language}: the contact, the order and the handover say «${word}»`, () => {
      for (const [file, path] of LABELS) {
        const json = JSON.parse(readFileSync(join(LOCALES, language, file), 'utf8'))
        expect(at(json, path), `${language}/${file}: ${path.join('.')}`).toBe(word)
      }
    })
  }

  it('no German string says «Zahlungskondition»', () => {
    for (const [file] of LABELS) {
      expect(readFileSync(join(LOCALES, 'de', file), 'utf8')).not.toMatch(/Zahlungskondition/)
    }
  })
})
