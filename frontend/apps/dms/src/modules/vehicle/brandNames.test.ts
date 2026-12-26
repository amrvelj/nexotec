import { describe, expect, it } from 'vitest'
import { catalogueBrandName, MAX_SUGGESTIONS, suggestBrands } from './brandNames'

// KAN-948 (Anto, 2026-12-25): «Marke» typed by hand proposes the catalogue's brands. The names below
// are the ones Anto's ruling gives, and a few with an accent or a second word.
const BRANDS = ['Alfa Romeo', 'BMW', 'Citroën', 'Mercedes-Benz', 'MINI', 'Volvo', 'VW']

describe('suggestBrands — the catalogue’s brands for what is typed (KAN-948)', () => {
  it('finds a brand by its name and by its second name', () => {
    expect(suggestBrands('Volk', BRANDS)).toEqual(['VW'])
    expect(suggestBrands('Volkswagen', BRANDS)).toEqual(['VW'])
    expect(suggestBrands('vw', BRANDS)).toEqual(['VW'])
    expect(suggestBrands('Merc', BRANDS)).toEqual(['Mercedes-Benz'])
  })

  it('answers from the first letter, a name’s beginning before a later word’s', () => {
    expect(suggestBrands('v', BRANDS)).toEqual(['Volvo', 'VW'])
    expect(suggestBrands('b', BRANDS)).toEqual(['BMW', 'Mercedes-Benz'])
    expect(suggestBrands('citroe', BRANDS)).toEqual(['Citroën'])
    expect(suggestBrands('mercedes b', BRANDS)).toEqual(['Mercedes-Benz'])
  })

  it('offers nothing for an empty field, an unknown make or a name with more behind it', () => {
    expect(suggestBrands('', BRANDS)).toEqual([])
    expect(suggestBrands('  ', BRANDS)).toEqual([])
    expect(suggestBrands('Studebaker', BRANDS)).toEqual([])
    expect(suggestBrands('VW Golf', BRANDS)).toEqual([])
  })

  it('offers a bounded number, each name once', () => {
    const many = Array.from({ length: 20 }, (_, i) => `Marke ${i}`)
    expect(suggestBrands('m', many)).toEqual(many.slice(0, MAX_SUGGESTIONS))
    expect(suggestBrands('vw', ['VW', 'VW'])).toEqual(['VW'])
  })
})

describe('catalogueBrandName — the catalogue’s spelling of a fully typed name (KAN-948)', () => {
  it('knows a catalogue name in other letters and a second name', () => {
    expect(catalogueBrandName('vw', BRANDS)).toBe('VW')
    expect(catalogueBrandName(' Mini ', BRANDS)).toBe('MINI')
    expect(catalogueBrandName('citroen', BRANDS)).toBe('Citroën')
    expect(catalogueBrandName('Volkswagen', BRANDS)).toBe('VW')
    expect(catalogueBrandName('VOLKSWAGEN', BRANDS)).toBe('VW')
  })

  it('leaves anything else to the seller', () => {
    for (const typed of ['', 'Volk', 'Merc', 'Mercedes', 'Mercedes Benz', 'VW Golf', 'Studebaker']) {
      expect(catalogueBrandName(typed, BRANDS), typed).toBeNull()
    }
  })

  it('reads a second name only where the catalogue has the brand, and prefers a brand of that very name', () => {
    expect(catalogueBrandName('Volkswagen', ['BMW'])).toBeNull()
    expect(catalogueBrandName('Volkswagen', [])).toBeNull()
    expect(catalogueBrandName('volkswagen', ['VW', 'Volkswagen'])).toBe('Volkswagen')
  })
})
