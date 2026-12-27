import { readdirSync, readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

// KAN-914 (D-A-50): the flag is called «Betriebs-Admin» in all four languages, everywhere it is
// meant — not «Manager», «Geschäftsführung», «direction» or «gerente». The job title
// «Geschäftsführer» is a different thing and stays.

const LOCALES = join(dirname(fileURLToPath(import.meta.url)), 'locales')

const OLD_WORDS: Record<string, RegExp> = {
  de: /Manager|Geschäftsführ|Geschäftsleitung/,
  en: /\bmanagers?\b|\bmanagement\b|\bbusiness admin\b/i,
  fr: /\bmanagers?\b|gérant|\bdirection\b|administrateur de (l'|votre )entreprise/i,
  it: /\bmanager\b|gerent[ei]|\bdirezione\b|amministratore (dell'|della sua )azienda/i,
}

/** Texts that say one of the words and do not mean the flag. */
const NOT_THE_FLAG = new Set([
  'userRole.gm', // the job title
  'userRole.finance_manager', // a job title too
  // «Richtung tauschen»: the direction of a vehicle merge.
  'vehicleDetail.mergeDialog.swap',
  'vehicleDetail.mergeDialog.refused.vinIntoChassisNumber',
  'apiRefusal.reasons.vehicle.vehicle_merge_vin_into_chassis_number',
  // KAN-914 part 2 rewrites these two with its onboarding texts, and then they leave this list.
  'onboarding.subtitle',
  'onboarding.review.nothingCommercial',
])

function texts(node: unknown, key: string): [string, string][] {
  if (typeof node === 'string') return [[key, node]]
  if (node === null || typeof node !== 'object') return []
  return Object.entries(node).flatMap(([name, value]) => texts(value, `${key}.${name}`))
}

function bundle(language: string): [string, string][] {
  return readdirSync(join(LOCALES, language))
    .filter((file) => file.endsWith('.json'))
    .flatMap((file) =>
      texts(JSON.parse(readFileSync(join(LOCALES, language, file), 'utf8')), file.replace(/\.json$/, '')),
    )
}

describe.each(Object.keys(OLD_WORDS))('the flag «Betriebs-Admin» in %s (KAN-914)', (language) => {
  const all = bundle(language)

  it('no text calls it by an older word', () => {
    expect(all.length).toBeGreaterThan(1000)
    const wrong = all.filter(([key, text]) => OLD_WORDS[language].test(text) && !NOT_THE_FLAG.has(key))
    expect(wrong.map(([key, text]) => `${key}: ${text}`)).toEqual([])
  })

  it('the user form, its list and the refusal page say «Betriebs-Admin»', () => {
    const named = new Map(all)
    for (const key of [
      'usersAdmin.fields.isDealerManager',
      'usersAdmin.fields.managerHint',
      'usersAdmin.managerBadge',
      'shell.administrationRefusal.title',
    ]) {
      expect(named.get(key), key).toContain('Betriebs-Admin')
    }
  })
})
