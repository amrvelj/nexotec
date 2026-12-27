import { describe, expect, it } from 'vitest'
import de from '../../i18n/locales/de'
import en from '../../i18n/locales/en'
import fr from '../../i18n/locales/fr'
import it_ from '../../i18n/locales/it'
import { ALL_SPEC_FIELDS, SPEC_REF_LIST_CODES, SPEC_SECTIONS, specFieldLabelKey } from './configurationOptions'
import { isReferenceListCode } from '../admin/referenceLists'

// KAN-459 — the read-only technical block renders every field of the
// technical registry with a label in the UI language: a key missing from a
// bundle renders a loud marker or an English fallback on the stock detail.
// KAN-923: the registry is the spec sheet's six sections.

const TECHNICAL_FIELDS = ALL_SPEC_FIELDS.filter((f) => !f.commercial)

/** The unit as a word of its own in the label («Tankinhalt l», «… (kWh)»), not
 * a letter inside another word («Tankinhalt» holds an «l»). */
function namesUnit(label: string, unit: string): boolean {
  const escaped = unit.replace(/[.*+?^${}()|[\]\\/]/g, '\\$&')
  return new RegExp(`(^|[\\s(])${escaped}($|[\\s)])`).test(label)
}

const BUNDLES = { de, en, fr, it: it_ } as Record<string, unknown>

function lookup(bundle: unknown, key: string): unknown {
  return key.split('.').reduce<unknown>((node, part) => (node as Record<string, unknown> | undefined)?.[part], bundle)
}

const KEYS = [
  'configurator.summary.technicalData',
  'configurator.spec.groups.colours',
  'configurator.colour.exterior',
  'configurator.colour.interior',
  ...SPEC_SECTIONS.map((s) => s.titleKey),
  ...TECHNICAL_FIELDS.map((f) => specFieldLabelKey(f.key as string)),
]

describe('technical data labels (KAN-459)', () => {
  it.each(Object.keys(BUNDLES))('every technical field has a label in %s', (lang) => {
    const missing = KEYS.filter((key) => {
      const value = lookup(BUNDLES[lang], key)
      return typeof value !== 'string' || value.trim() === ''
    })
    expect(missing).toEqual([])
  })

  it.each(Object.keys(BUNDLES))('no label names a unit — the value and the input carry it (KAN-923), in %s', (lang) => {
    // «Anhängelast (kg)» wrapped in a narrow column; the unit now sits inside
    // the input and after the read-only value («1'600 kg»).
    const wrong = ALL_SPEC_FIELDS.map((f) => ({ key: f.key, unit: f.unit, label: lookup(BUNDLES[lang], specFieldLabelKey(f.key as string)) as string }))
      .filter(({ unit, label }) => /\([^)]*\)\s*$/.test(label) || (unit != null && namesUnit(label, unit)))
    expect(wrong).toEqual([])
  })

  it('offers the size class and the type-approval class as two fields with two lists (KAN-587)', () => {
    // «Fahrzeugklasse» is the size class auto-i-dat sends (Kleinwagen …
    // Luxusklasse); M1/N1/L3e/L1e have their own field — one list for both
    // would offer a homologation class where a size is asked.
    const lists = Object.fromEntries(ALL_SPEC_FIELDS.map((f) => [f.key, f.listCode]))
    expect(lists.vehicleClass).toBe('vehicle_class')
    expect(lists.homologationClass).toBe('homologation_class')
    expect(specFieldLabelKey('homologationClass')).toBe('configurator.spec.fields.homologationClass')
  })

  it('every reference list a spec field picks from is one platform staff can maintain', () => {
    expect(SPEC_REF_LIST_CODES.filter((code) => !isReferenceListCode(code))).toEqual([])
  })

  it('marks the commercial list price and its year, which the technical data leaves out', () => {
    expect(ALL_SPEC_FIELDS.filter((f) => f.commercial).map((f) => f.key)).toEqual(['basePrice', 'basePriceYear'])
    expect(TECHNICAL_FIELDS.map((f) => f.key)).not.toContain('basePrice')
  })
})
