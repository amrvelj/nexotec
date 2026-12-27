// @vitest-environment jsdom
import { useState } from 'react'
import { MantineProvider } from '@mantine/core'
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import i18n from '../../../../i18n'
import { beginningsLost, keyByKey } from '../../../../test/keyByKey'
import { testTheme } from '../../../../test/testTheme'
import { specFieldLabelKey, type SpecFieldDef } from '../../configurationOptions'
import { SpecFieldInput } from './ConfiguratorSpecFields'

// KAN-1652: «0.5» became 5 while it was typed, and a lone «-» went into the draft: as «-» in an amount or a
// decimal field, as NaN (sent as no figure at all) in a whole one.

type Value = string | number | null

function renderField(field: SpecFieldDef, stored: Value) {
  const sent: Value[] = []
  let bring: (value: Value) => void = () => {}
  function Draft() {
    const [value, setValue] = useState<Value>(stored)
    bring = setValue
    const [change] = useState(() => (_key: unknown, next: Value) => {
      sent.push(next)
      setValue(next)
    })
    return (
      <SpecFieldInput field={field} value={value} unmappedCodes={[]} marked={false} source="provider" refLabels={undefined} onSpecChange={change} />
    )
  }
  render(
    <MantineProvider theme={testTheme}>
      <Draft />
    </MantineProvider>,
  )
  return {
    user: userEvent.setup(),
    input: screen.getByLabelText(i18n.t(specFieldLabelKey(field.key as string))),
    sent,
    bring: (value: Value) => act(() => bring(value)),
  }
}

describe('SpecFieldInput keeps a figure while it is typed (KAN-1652)', () => {
  it('an amount: key by key, sent as a decimal string, a lone «-» never', async () => {
    const { user, input, sent, bring } = renderField({ key: 'basePrice', kind: 'chf' }, '42500.00')
    expect(input).toHaveValue("CHF 42'500.00")
    expect(await beginningsLost(user, input, { prefix: 'CHF ' })).toEqual([])
    expect(sent.at(-1)).toBeNull()
    await user.tab()
    expect(await screen.findByText(i18n.t('common.notYetANumber'))).toBeInTheDocument()
    expect(input).toHaveAttribute('data-refused-entry')
    await keyByKey(user, input, '0,5')
    expect(sent.at(-1)).toBe('0.5')
    expect(sent.every((value) => value === null || Number.isFinite(Number(value)))).toBe(true)

    // The provider's figure from a re-sync replaces what the field shows.
    bring('43000.00')
    expect(input).toHaveValue("CHF 43'000")
  })

  it('a whole figure: a number, its decimals refused instead of the point dropped', async () => {
    const { user, input, sent } = renderField({ key: 'cylinders', kind: 'int' }, 4)
    expect(await beginningsLost(user, input)).toEqual([])
    await keyByKey(user, input, '4.5')
    await user.tab()
    expect(await screen.findByText(i18n.t('common.wholeNumber'))).toBeInTheDocument()
    expect(sent.every((value) => value === null || Number.isInteger(value))).toBe(true)
    await keyByKey(user, input, '6')
    expect(sent.at(-1)).toBe(6)
    expect(screen.queryByText(i18n.t('common.wholeNumber'))).not.toBeInTheDocument()
  })
})
