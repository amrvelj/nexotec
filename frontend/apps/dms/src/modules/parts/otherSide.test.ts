import { describe, expect, it } from 'vitest'
import { otherSide } from './partsOptions'

// KAN-1268: the dialog's preview names the figure the server keeps (`core.money.Price`,
// `to_rappen`: exact, once to the Rappen, half up) — never a floating-point near miss.
describe('otherSide', () => {
  it('works the other side out exactly, half up to the Rappen', () => {
    // 5.00 × 1.081 = 5.405 exactly: half up is 5.41 (a float rounds it to 5.40).
    expect(otherSide('5', 'net', '8.10')).toBe(5.41)
    expect(otherSide(19, 'net', '8.1')).toBe(20.54)
    expect(otherSide('95', 'net', '8.10')).toBe(102.7)
    // 10.00 with VAT is 9.2506… net.
    expect(otherSide('10', 'gross', '8.10')).toBe(9.25)
    expect(otherSide('30.1234', 'gross', '8.10')).toBe(27.87)
  })

  it('says nothing without a rate or a plain figure', () => {
    expect(otherSide('5', 'net', null)).toBeNull()
    expect(otherSide('', 'net', '8.10')).toBeNull()
    expect(otherSide('1.23456', 'net', '8.10')).toBeNull()
  })
})
