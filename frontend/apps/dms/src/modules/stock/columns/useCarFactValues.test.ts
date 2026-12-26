import '../../../test/texts'
import { describe, expect, it } from 'vitest'
import { isCarFactField } from './useCarFactValues'

// KAN-1644: a column id is one of the three car-fact fields only as an own key of the lists — `in`
// also took a name every object inherits.
describe('isCarFactField', () => {
  it('knows the three fields', () => {
    expect(['fuelType', 'transmission', 'bodyStyle'].every(isCarFactField)).toBe(true)
  })

  it('takes no inherited name and no other column', () => {
    expect(['toString', 'constructor', 'hasOwnProperty', '__proto__', 'vin'].some(isCarFactField)).toBe(false)
  })
})
