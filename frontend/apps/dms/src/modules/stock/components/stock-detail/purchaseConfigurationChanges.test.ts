import { describe, expect, it } from 'vitest'
import { configurationRead } from '../../../vehicle/test/configuratorFixtures'
import type { ConfigurationRead } from '../../../../api/types'
import { purchaseConfigurationChanges } from './purchaseConfigurationChanges'

// KAN-1265 PR 11 (ruling z): what changed while the purchase was open, against the configuration it opened with.
const option = (description: string, selected: boolean, variantOptionId: string | null = description): ConfigurationRead['options'][number] => ({
  id: `o-${description}-${selected}`, description, equipmentFeatures: [], isIncluded: false, isPackage: false, optionCode: null,
  optionGroup: null, price: '100.00', selected, sequence: 1, variantOptionId,
})

describe('purchaseConfigurationChanges', () => {
  it('names the colour, each option added or dropped, and the VIN, in that order', () => {
    const before = configurationRead({ exteriorColour: 'Weiss', options: [option('Panoramadach', true), option('Anhängerkupplung', false)] })
    // A save may write the option rows anew: the same option is known by its catalogue identity.
    const after = configurationRead({ exteriorColour: 'Schwarz', options: [option('Panoramadach', false), option('Anhängerkupplung', true)] })
    expect(purchaseConfigurationChanges(before, after, true)).toEqual([
      { kind: 'colour', from: 'Weiss', to: 'Schwarz' },
      { kind: 'added', option: expect.objectContaining({ description: 'Anhängerkupplung' }) },
      { kind: 'removed', option: expect.objectContaining({ description: 'Panoramadach' }) },
      { kind: 'vin' },
    ])
  })

  it('finds nothing in a configuration unchanged, or one rewritten with the same choices', () => {
    const before = configurationRead({ exteriorColour: 'Weiss', options: [option('Panoramadach', true)] })
    const rewritten = configurationRead({ exteriorColour: 'Weiss', options: [{ ...option('Panoramadach', true), id: 'new-row' }] })
    expect(purchaseConfigurationChanges(before, before, false)).toEqual([])
    expect(purchaseConfigurationChanges(before, rewritten, false)).toEqual([])
    expect(purchaseConfigurationChanges(null, before, false)).toEqual([])
  })
})
