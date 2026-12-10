import { describe, expect, it } from 'vitest'
import type { VehicleSpecBlockRead } from '../../api/types'
import { CODED_FIELDS, SPEC_SECTIONS, type ConfigurationSheetFieldKey } from './configurationOptions'

// KAN-923 (Anto, 2026-12-08, option 1; UI/UX Specification «Editable values
// and the vehicle spec sheet»): the spec sheet is six named sections —
// Fahrzeugtyp · Motor & Antrieb · Masse & Gewichte · Verbrauch & Emissionen ·
// Abmessungen · Zulassung — and every field of the form sits in exactly one.

// Every key of the ADR-071 spec block. A key the API adds or drops fails
// `tsc` here (the record must name each key once), so a new field cannot
// miss its section silently.
const SPEC_BLOCK_KEYS: Record<keyof VehicleSpecBlockRead, true> = {
  basePrice: true, basePriceYear: true, batteryCapacityKwh: true, co2Gkm: true, consumptionExtraUrban: true,
  consumptionMixed: true, consumptionNorm: true, consumptionUrban: true, cylinders: true, displacementCcm: true,
  doors: true, emissionStandard: true, energyConsumptionKwh: true, engineCycle: true, gears: true,
  homologationClass: true, importcode: true, kw: true, modelTypeName: true, modelYear: true, payloadKg: true,
  priceIsNet: true, productionFrom: true, productionTo: true, ps: true, rangeKm: true, seats: true, systemKw: true,
  tankCapacityL: true, totalKw: true, totalPs: true, towingCapacityKg: true, trimName: true,
  valuationClassification: true, vehicleClass: true, weightEmptyKg: true, weightTotalKg: true, werkscode: true,
  wheelbaseMm: true,
}
// The catalogue's flag on its own list price — never entered, never shown
// (as before KAN-923: the form never offered it).
const NOT_ON_THE_SHEET = new Set(['priceIsNet'])

const CONFIGURATION_FIELDS: Record<ConfigurationSheetFieldKey, true> = {
  brandDisplayName: true, modelGroupName: true, variantName: true, vin: true, firstRegistrationDate: true, mileageKm: true,
}

const sheetKey = (f: (typeof SPEC_SECTIONS)[number]['fields'][number]): string =>
  f.source === 'spec' ? `spec:${String(f.def.key)}` : `${f.source}:${f.key}`

describe('the spec sheet registry (KAN-923)', () => {
  it('is the six sections Anto named, in his order', () => {
    expect(SPEC_SECTIONS.map((s) => s.id)).toEqual(['vehicleType', 'powertrain', 'weights', 'consumption', 'dimensions', 'registration'])
  })

  it('puts every field of the form in exactly one section', () => {
    const placed = SPEC_SECTIONS.flatMap((s) => s.fields.map(sheetKey))
    const expected = [
      ...Object.keys(SPEC_BLOCK_KEYS).filter((k) => !NOT_ON_THE_SHEET.has(k)).map((k) => `spec:${k}`),
      ...CODED_FIELDS.map((f) => `coded:${f.key}`),
      ...Object.keys(CONFIGURATION_FIELDS).map((k) => `configuration:${k}`),
    ]
    // Exactly once: no duplicates, and nothing missing or extra.
    expect(placed.length).toBe(new Set(placed).size)
    expect([...placed].sort()).toEqual([...expected].sort())
  })

  it('assigns the fields the staging report named to the sections their names say', () => {
    const sectionOf = (key: string) => SPEC_SECTIONS.find((s) => s.fields.some((f) => sheetKey(f).endsWith(`:${key}`)))?.id
    expect(sectionOf('displacementCcm')).toBe('powertrain')
    expect(sectionOf('weightEmptyKg')).toBe('weights')
    expect(sectionOf('weightTotalKg')).toBe('weights')
    expect(sectionOf('towingCapacityKg')).toBe('weights')
    expect(sectionOf('energyConsumptionKwh')).toBe('consumption')
    expect(sectionOf('batteryCapacityKwh')).toBe('consumption')
    expect(sectionOf('consumptionNorm')).toBe('consumption')
    expect(sectionOf('wheelbaseMm')).toBe('dimensions')
    expect(sectionOf('firstRegistrationDate')).toBe('registration')
    expect(sectionOf('vin')).toBe('registration')
  })
})
