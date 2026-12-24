import { describe, expect, it } from 'vitest'
import { configurationRead } from './test/configuratorFixtures'
import { optionPriceShown, paidExtras } from './configurationExtras'
import type { ConfigurationOptionRead } from '../../api/types'

// KAN-1265 PR 9b (Anto, 24.12.2026, ruling s): «Bestellte Konfiguration» lists what a built
// configuration cost on top of its variant — by the rule the summary card says its prices by.

const option = (id: string, sequence: number, overrides: Partial<ConfigurationOptionRead> = {}): ConfigurationOptionRead => ({
  id, sequence, description: `Option ${id}`, equipmentFeatures: [], isIncluded: false, isPackage: false, optionCode: null,
  optionGroup: null, price: '100.00', selected: true, variantOptionId: null, ...overrides,
})

describe('paidExtras', () => {
  it('the paid colour, then each selected option that costs extra, in the configuration\'s order', () => {
    const configuration = configurationRead({
      exteriorColour: 'Kings Red', exteriorColourSurcharge: '890.00',
      options: [
        option('late', 3, { price: '1450.00' }),
        option('early', 1, { price: '620.00' }),
        option('included', 2, { isIncluded: true }),
        option('unselected', 4, { selected: false }),
        option('free', 5, { price: '0.00' }),
        option('unpriced', 6, { price: null }),
      ],
    })
    const extras = paidExtras(configuration)
    expect(extras.colour).toEqual({ name: 'Kings Red', price: '890.00' })
    expect(extras.options.map((o) => o.id)).toEqual(['early', 'late'])
  })

  it('a colour without a surcharge is not listed', () => {
    expect(paidExtras(configurationRead({ exteriorColour: 'Weiss', exteriorColourSurcharge: '0.00' })).colour).toBeNull()
    expect(paidExtras(configurationRead({ exteriorColour: 'Weiss', exteriorColourSurcharge: null })).colour).toBeNull()
  })

  it('a recorded car lists nothing: its prices are the catalogue\'s, not what was paid', () => {
    const recorded = configurationRead({ mode: 'record', exteriorColour: 'Kings Red', exteriorColourSurcharge: '890.00', options: [option('a', 1)] })
    expect(paidExtras(recorded)).toEqual({ colour: null, options: [] })
    expect(optionPriceShown(recorded, option('a', 1))).toBe(false)
  })
})
