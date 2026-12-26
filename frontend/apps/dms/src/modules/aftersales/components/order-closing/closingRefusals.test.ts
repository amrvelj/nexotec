import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

// KAN-1266: the former tab «Verrechnung» is the page «Abschluss». A refusal that sends the reader there
// names the page by its title, in every language.

const LOCALES = join(dirname(fileURLToPath(import.meta.url)), '../../../../i18n/locales')
const bundle = (language: string, file: string) => JSON.parse(readFileSync(join(LOCALES, language, file), 'utf8')) as Record<string, string>

describe.each(['de', 'fr', 'it', 'en'])('the refusals that lead to «Abschluss» (%s)', (language) => {
  it.each(['service_order_not_ready_for_billing', 'service_order_position_time_to_bill_chosen'])('%s names the page by its title', (reason) => {
    expect(bundle(language, 'apiRefusal.reasons.aftersales.json')[reason]).toContain(`«${bundle(language, 'serviceOrderClosing.json').title}»`)
  })
})
