import { describe, expect, it } from 'vitest'
import { numberPatternParts } from './numberPatternParts'

const year = { kind: 'year' }
const location = { kind: 'location' }
const literal = (text: string) => ({ kind: 'literal', text })
const counter = (digits: number) => ({ kind: 'counter', digits })

describe('numberPatternParts (KAN-1674)', () => {
  it.each([
    ['SA-{year}-{counter:5}', [literal('SA'), year, counter(5)]],
    ['O-{counter:6}', [literal('O'), counter(6)]],
    ['{counter:1}', [counter(1)]],
    ['{year}{counter:4}', [year, counter(4)]],
    ['{location_code}/{counter:4}.{year}', [location, counter(4), year]],
    // A separator between, before or after the parts is not a part; one inside a text belongs to it.
    ['_R./-{year}_-{counter:3}-', [literal('R'), year, counter(3)]],
    ['A-B-{counter:4}-X2', [literal('A-B'), counter(4), literal('X2')]],
  ])('reads %s', (pattern, parts) => {
    expect(numberPatternParts(pattern)).toEqual(parts)
  })

  it.each(['', 'SA-', '{year}', '{counter:0}', '{counter:12}', '{counter}', '{month}-{counter:5}', '{counter:5}{counter:5}', 'A{-{counter:5}'])(
    'has no words for %s',
    (pattern) => {
      expect(numberPatternParts(pattern)).toBeNull()
    },
  )
})
