import { describe, expect, it as test } from 'vitest'
import de from './locales/de'
import fr from './locales/fr'
import it from './locales/it'
import en from './locales/en'

// KAN-1681 — since KAN-1672 a whole vehicle number (F-000123) finds only a car the dealer group
// knows: another car answers like a number that does not exist. The empty vehicle list may
// therefore send the user to the full VIN and the Stammnummer only, never to the vehicle number.

type LocaleTree = { [key: string]: string | LocaleTree }

const LOCALES: Record<string, LocaleTree> = { de, fr, it, en }

const VIN = /\bVIN\b/
const STAMMNUMMER: Record<string, RegExp> = { de: /Stammnummer/, fr: /numéro souche/, it: /numero base/, en: /Stammnummer/ }
const VEHICLE_NUMBER: Record<string, RegExp> = {
  de: /Fahrzeugnummer/i,
  fr: /numéro de véhicule/i,
  it: /numero di veicolo/i,
  en: /vehicle number/i,
}

// A promise that a car is found by it — not a search box's placeholder, which is right: a whole vehicle number
// still finds the group's own cars.
const FINDS: Record<string, RegExp> = { de: /\bfinden Sie\b/, fr: /\bvous trouvez\b/i, it: /\btrova\b/i, en: /\byou find\b/i }

function text(tree: LocaleTree, path: string): string {
  const value = path.split('.').reduce<string | LocaleTree>((node, key) => (node as LocaleTree)[key], tree)
  if (typeof value !== 'string') throw new Error(`${path} is not a text`)
  return value
}

function strings(tree: LocaleTree): string[] {
  return Object.values(tree).flatMap((value) => (typeof value === 'string' ? [value] : strings(value)))
}

describe('the empty vehicle list names only what finds another car (KAN-1681)', () => {
  for (const [language, tree] of Object.entries(LOCALES)) {
    for (const key of ['vehiclesList.emptyState.description', 'vehiclesList.emptyFilteredState.description']) {
      test(`${language}: ${key}`, () => {
        const sentence = text(tree, key)
        expect(sentence).toMatch(VIN)
        expect(sentence).toMatch(STAMMNUMMER[language])
        expect(sentence).not.toMatch(VEHICLE_NUMBER[language])
      })
    }

    test(`${language}: no other text promises another car by its vehicle number`, () => {
      const promises = strings(tree).filter(
        (value) => FINDS[language].test(value) && VIN.test(value) && VEHICLE_NUMBER[language].test(value),
      )
      expect(promises).toEqual([])
    })
  }
})
