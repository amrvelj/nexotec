import { describe, expect, it } from 'vitest'
import { configurationLabel } from './configurationLabel'

// KAN-1004 (KAN-919's rule): brand, model group and variant, each said once.
describe('configurationLabel', () => {
  it('names the model once when the variant name starts with it', () => {
    expect(
      configurationLabel({ brandDisplayName: 'Volkswagen', modelGroupName: 'Golf', variantName: 'Golf GTI', catalogueVariantLabel: null }),
    ).toBe('Volkswagen Golf GTI')
  })

  it('keeps the parts that repeat nothing, and falls back to the catalogue label, then the dash', () => {
    expect(
      configurationLabel({ brandDisplayName: 'Volkswagen', modelGroupName: 'Golf', variantName: '1.5 eTSI Life', catalogueVariantLabel: null }),
    ).toBe('Volkswagen Golf 1.5 eTSI Life')
    expect(configurationLabel({ brandDisplayName: null, modelGroupName: null, variantName: null, catalogueVariantLabel: 'VW Golf' })).toBe('VW Golf')
    expect(configurationLabel({ brandDisplayName: null, modelGroupName: null, variantName: null, catalogueVariantLabel: null })).toBe('—')
  })
})
