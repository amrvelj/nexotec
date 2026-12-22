import { describe, expect, it } from 'vitest'
import de from '../../../../i18n/locales/de/stockDetail.json'
import fr from '../../../../i18n/locales/fr/stockDetail.json'
import itLocale from '../../../../i18n/locales/it/stockDetail.json'
import en from '../../../../i18n/locales/en/stockDetail.json'

// KAN-1265: the car page's top speaks DE, FR, IT and EN, every text of it.
// Plural forms differ by language (fr and it carry `_many`, KAN-1025), so
// each language is checked against the keys the hero renders.

type Tree = { [key: string]: string | Tree }

function flatten(tree: Tree, prefix = ''): Record<string, string> {
  return Object.fromEntries(
    Object.entries(tree).flatMap(([key, value]) =>
      typeof value === 'string' ? [[`${prefix}${key}`, value]] : Object.entries(flatten(value, `${prefix}${key}.`)),
    ),
  )
}

const RENDERED = [
  'lastChanged',
  'noPhotos',
  'photoCount_one',
  'photoCount_other',
  'kind.used',
  'kind.new',
  'kind.tradeIn',
  'state.bought',
  'state.notBought',
  'listedSince',
  'facts.firstRegistration',
  'facts.newCar',
  'facts.odometer',
  'facts.exWorks',
  'facts.fuel',
  'facts.transmission',
  'facts.location',
  'facts.onTheWay',
  'facts.daysInStock',
  'price.caption',
  'price.inclVat',
  'price.none',
  'price.change',
  'price.costBasis',
  'price.margin',
  'price.open',
  'price.internal',
  'price.marginValue',
]

const LANGUAGES = { de, fr, it: itLocale, en } as unknown as Record<string, { hero: Tree }>

describe('the car page\'s top in four languages (KAN-1265)', () => {
  it.each(Object.keys(LANGUAGES))('%s has every key the hero renders, none empty', (lng) => {
    const hero = flatten(LANGUAGES[lng].hero)
    for (const key of RENDERED) expect(hero[key]?.trim(), `${lng}: stockDetail.hero.${key}`).toBeTruthy()
    if (lng === 'fr' || lng === 'it') expect(hero.photoCount_many?.trim()).toBeTruthy()
    // Placeholders survive translation.
    expect(hero.lastChanged).toContain('{{date}}')
    expect(hero.listedSince).toContain('{{date}}')
    expect(hero.photoCount_other).toContain('{{count, number}}')
    expect(hero['price.marginValue']).toContain('{{amount}}')
    expect(hero['price.marginValue']).toContain('{{percent}}')
  })

  it('no language keeps another\'s words where they must differ', () => {
    const texts = Object.fromEntries(Object.entries(LANGUAGES).map(([lng, bundle]) => [lng, flatten(bundle.hero)]))
    for (const key of ['noPhotos', 'state.notBought', 'price.none', 'price.change', 'facts.exWorks', 'facts.onTheWay', 'price.open', 'price.internal']) {
      expect(new Set(Object.values(texts).map((t) => t[key])).size, key).toBe(4)
    }
  })
})
