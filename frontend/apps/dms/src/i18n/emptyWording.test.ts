import { describe, expect, it as test } from 'vitest'
import de from './locales/de'
import fr from './locales/fr'
import it from './locales/it'
import en from './locales/en'

// KAN-923 (Anto, 2026-12-08, option 1; UI/UX Specification «Editable values
// and the vehicle spec sheet»): an empty value reads «Nicht angegeben» /
// «Non renseigné» / «Non impostato» / «Not set» everywhere, from one shared
// key (`common.notSet`). The old wordings («Nicht gesetzt», «Non défini»,
// «Non definito») and the contact screen's own copy of the key are gone.
// Sentences that use «nicht gesetzt» as a verb («ist … nicht gesetzt»,
// «Noch nicht gesetzt» for a password) are not the empty label and stay.

type LocaleTree = { [key: string]: string | LocaleTree }

function flatten(tree: LocaleTree, prefix = ''): [string, string][] {
  return Object.entries(tree).flatMap(([key, value]) => {
    const path = prefix ? `${prefix}.${key}` : key
    return typeof value === 'string' ? [[path, value] as [string, string]] : flatten(value, path)
  })
}

const LOCALES: Record<string, LocaleTree> = { de, fr, it, en }

const RETIRED = [/^nicht gesetzt$/i, /^non d[ée]fini[e]?$/i, /^non definit[oa]$/i, /\bgilt (dort )?als nicht gesetzt\b/i, /\bnon d[ée]finie?\b/i, /\bnon definit[oa]\b/i]

describe('the empty wording (KAN-923)', () => {
  test('common.notSet reads the ruled wording in every language', () => {
    const wording = Object.fromEntries(
      Object.entries(LOCALES).map(([lng, tree]) => [lng, (tree.common as LocaleTree).notSet]),
    )
    expect(wording).toEqual({ de: 'Nicht angegeben', fr: 'Non renseigné', it: 'Non impostato', en: 'Not set' })
  })

  for (const [lng, tree] of Object.entries(LOCALES)) {
    test(`no ${lng} value uses a retired empty wording`, () => {
      const offenders = flatten(tree).filter(([, value]) => RETIRED.some((re) => re.test(value.trim())))
      expect(offenders).toEqual([])
    })

    test(`${lng} keeps no screen-local copy of the empty label`, () => {
      const contactDetail = tree.contactDetail as LocaleTree
      expect((contactDetail.overview as LocaleTree).notSet).toBeUndefined()
    })
  }
})
