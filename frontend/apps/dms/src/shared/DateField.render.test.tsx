// @vitest-environment jsdom
import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { installFakeBackend } from '../test/fakeBackend'
import { renderWithProviders } from '../test/renderWithProviders'
import { DateField, TimeField } from './DateField'

// KAN-1045 — a form hears of a day or a time while it is typed, as it did from the browser's own
// field. Heard only once the field is left, a message that depends on it went away on the mouse
// down of «Speichern», the button moved from under the pointer, and the press was lost
// (`e2e-layout/bookWorkFirstClick.layout.ts` shows that in a real browser).

type Take = (value: string) => void

beforeEach(() => {
  installFakeBackend([])
})

describe('DateField and TimeField hand a readable value on while it is typed (KAN-1045)', () => {
  it('the day, once it reads as one, and the emptied field', async () => {
    const user = userEvent.setup()
    const onChange = vi.fn<Take>()
    function Form() {
      const [day, setDay] = useState('2026-03-05')
      return <DateField label="Datum" value={day} onChange={(next) => { onChange(next); setDay(next) }} />
    }
    renderWithProviders(<Form />)
    const field = screen.getByLabelText('Datum')
    await user.clear(field)
    await user.type(field, '1.12.202')
    expect(onChange.mock.calls).toEqual([['']])
    await user.type(field, '6')
    expect(onChange.mock.calls).toEqual([[''], ['2026-12-01']])
    expect(field).toHaveValue('1.12.2026')
    await user.tab()
    expect(onChange).toHaveBeenCalledTimes(2)
    expect(field).toHaveValue('01.12.2026')
  })

  it('the time', async () => {
    const user = userEvent.setup()
    const onChange = vi.fn<Take>()
    function Form() {
      const [time, setTime] = useState('')
      return <TimeField label="Zeit" value={time} onChange={(next) => { onChange(next); setTime(next) }} />
    }
    renderWithProviders(<Form />)
    await user.type(screen.getByLabelText('Zeit'), '16:00')
    expect(onChange.mock.calls).toEqual([['16:00']])
    await user.tab()
    expect(onChange).toHaveBeenCalledTimes(1)
  })

  it('`onlyWhenLeft`: a field that saves what it is given hears of the day once it is left', async () => {
    const user = userEvent.setup()
    const onChange = vi.fn<Take>()
    renderWithProviders(<DateField label="Datum" value="2026-03-05" onChange={onChange} onlyWhenLeft />)
    const field = screen.getByLabelText('Datum')
    await user.clear(field)
    await user.type(field, '01.12.2026')
    expect(onChange).not.toHaveBeenCalled()
    await user.tab()
    expect(onChange.mock.calls).toEqual([['2026-12-01']])
  })
})
