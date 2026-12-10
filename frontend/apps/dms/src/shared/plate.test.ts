import { describe, expect, it } from 'vitest'
import { formatPlate } from './plate'

// KAN-948: a valuation's plate read «ZH348117» — the register's spelling is «ZH 348117».
describe('formatPlate (KAN-948)', () => {
  it.each([
    ['ZH348117', 'ZH 348117'],
    ['ZH 348117', 'ZH 348117'],
    ['zh-348 117', 'ZH 348117'],
    [' be.12 ', 'BE 12'],
  ])('%s reads %s', (typed, shown) => {
    expect(formatPlate(typed)).toBe(shown)
  })

  it.each([['D-AB 1234'], ['XX123'], ['ZH1234567'], ['U 1234'], ['ZH012'], ['zh-012']])('%s is no Swiss plate and stays as typed', (typed) => {
    expect(formatPlate(typed)).toBe(typed)
  })
})
