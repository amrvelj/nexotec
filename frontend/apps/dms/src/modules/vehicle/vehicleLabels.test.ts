import { describe, expect, it } from 'vitest'
import { endsWithWords, vehicleLabel, vehicleLabelParts, withoutLeadingWords } from './vehicleLabels'

// Every name here is invented («Testmarke»), as the fixtures are.
describe('vehicleLabel (KAN-919)', () => {
  it('says the brand once when the model description repeats it', () => {
    expect(vehicleLabel(['Test Marke', 'Test Marke Prüfling Evo 2.0'])).toBe('Test Marke Prüfling Evo 2.0')
    expect(vehicleLabel(['Testmarke', 'TESTMARKE Prüfling'])).toBe('Testmarke Prüfling')
  })

  it('says the model once when the variant name repeats it', () => {
    expect(vehicleLabel(['Testmarke', 'Prüfling', 'Prüfling GT 2.0'])).toBe('Testmarke Prüfling GT 2.0')
    expect(vehicleLabel(['Testmarke', 'Prüfling', 'Testmarke Prüfling GT'])).toBe('Testmarke Prüfling GT')
  })

  it('leaves out a trim the variant name already ends with', () => {
    expect(vehicleLabel(['Testmarke', 'Prüfling', '2.0 T 300 S', 'S'])).toBe('Testmarke Prüfling 2.0 T 300 S')
    expect(vehicleLabel(['Testmarke', 'Prüfling', '2.0 T 300', 'S'])).toBe('Testmarke Prüfling 2.0 T 300 S')
  })

  it('never drops a word from the middle and skips empty parts', () => {
    expect(vehicleLabel(['Testmarke', null, 'Sport Prüfling', ''])).toBe('Testmarke Sport Prüfling')
    expect(vehicleLabel(['Testmarke', 'Prüfling', 'Prüflingsport'])).toBe('Testmarke Prüfling Prüflingsport')
  })
})

describe('vehicleLabelParts', () => {
  it('keeps each part apart, minus what an earlier part already said', () => {
    expect(vehicleLabelParts(['Testmarke', 'Prüfling', 'Prüfling 2.0 T 300 S', 'S'])).toEqual(['Testmarke', 'Prüfling', '2.0 T 300 S'])
  })
})

describe('the word helpers', () => {
  it('match whole words only', () => {
    expect(withoutLeadingWords('Test', 'Testmarke Prüfling')).toBe('Testmarke Prüfling')
    expect(withoutLeadingWords(null, 'Prüfling')).toBe('Prüfling')
    expect(endsWithWords('2.0 T 300 S', 's')).toBe(true)
    expect(endsWithWords('2.0 T 300S', 'S')).toBe(false)
  })
})
