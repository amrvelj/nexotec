import { waitFor } from '@testing-library/react'
import type { UserEvent } from '@testing-library/user-event'
import { expect } from 'vitest'

/** KAN-1652 — types `keys` into a number field one by one, over what it holds, and says what it
 * showed after each: a figure that is read while it is typed loses its beginning («0.», «-»). */
export async function keyByKey(user: UserEvent, field: HTMLElement, keys: string): Promise<string[]> {
  const input = field as HTMLInputElement
  // An opening dialog gives a field of its own the focus a moment later: not while something is typed.
  const dialog = input.closest('[role="dialog"]')
  if (dialog) await waitFor(() => expect(dialog.contains(document.activeElement)).toBe(true))
  await user.clear(input)
  const shown: string[] = []
  for (const key of keys) {
    await user.keyboard(key)
    shown.push(input.value)
  }
  return shown
}

/** What every number field shows for these four: a comma is the decimal point, and the input itself
 * writes the zero before «.5». */
export const BEGINNINGS: [keys: string, shown: string[]][] = [
  ['0.5', ['0', '0.', '0.5']],
  ['0,5', ['0', '0.', '0.5']],
  ['.5', ['.', '0.5']],
  ['-', ['-']],
]

/** Types the four beginnings into a field and answers those it did not show as typed: [] is right. */
export async function beginningsLost(user: UserEvent, field: HTMLElement, { prefix = '', suffix = '' } = {}): Promise<string[]> {
  const lost: string[] = []
  for (const [keys, expected] of BEGINNINGS) {
    const shown = await keyByKey(user, field, keys)
    // A lone «-» stands without the unit.
    const wanted = expected.map((text) => (text === '-' ? text : `${prefix}${text}${suffix}`))
    if (shown.join('|') !== wanted.join('|')) lost.push(`${keys}: ${shown.join(' | ')}`)
  }
  return lost
}
