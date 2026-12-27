// @vitest-environment jsdom
import { useState } from 'react'
import { NumberInput } from '@mantine/core'
import { ChfInput, FormDialog } from '@nexotec/ui-kit'
import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../i18n'
import { installFakeBackend } from '../test/fakeBackend'
import { beginningsLost, keyByKey } from '../test/keyByKey'
import { renderWithProviders } from '../test/renderWithProviders'
import { figureOf, isBeginning, type NumberEntry } from './numberEntry'
import { useDraftFigure } from './useDraftFigure'
import { useOptionalNumberEntry } from './useOptionalNumberEntry'

// KAN-1652 — a number field that may stay empty. The input takes a lone «-» or «.» out by itself as it is
// left, and an empty field there reads as «no figure»: the save would clear the figure it had.

const t = (key: string) => i18n.t(key)

describe('figureOf', () => {
  it('reads a figure, and none from an empty field or a beginning', () => {
    expect([5, '5', '0.', '.5', '-0', ' 7 '].map(figureOf)).toEqual([5, 5, 0, 0.5, -0, 7])
    expect(['', ' ', '-', '.', '-.', Number.NaN].map(figureOf)).toEqual(['', '', '', '', '', ''])
    expect(['', 5, '0.', '-', '.'].map(isBeginning)).toEqual([false, false, false, true, true])
  })
})

beforeEach(() => {
  installFakeBackend([])
})

async function openForm({ whole = false } = {}) {
  const saved = vi.fn<(figure: number | '') => void>()
  function Form() {
    const [entry, setEntry] = useState<NumberEntry>(500)
    const input = useOptionalNumberEntry(entry, setEntry, { whole })
    return (
      <FormDialog opened title="Form" onClose={() => {}} submitLabel="Save" cancelLabel="Cancel" onSubmit={() => saved(figureOf(entry))}>
        {whole ? <NumberInput label="Figure" {...input.field()} /> : <ChfInput label="Figure" {...input.field()} />}
        <button type="button">elsewhere</button>
      </FormDialog>
    )
  }
  renderWithProviders(<Form />)
  const field = screen.getByRole('textbox', { name: 'Figure' })
  // The dialog gives its first field the focus once it stands; before that it would take it from the typing.
  await waitFor(() => expect(field).toHaveFocus())
  return { saved, user: userEvent.setup(), field, save: screen.getByRole('button', { name: 'Save' }) }
}

describe('useOptionalNumberEntry', () => {
  it('shows every beginning as typed', async () => {
    const { user, field } = await openForm()
    expect(await beginningsLost(user, field, { prefix: 'CHF ' })).toEqual([])
  })

  it.each(['-', '.'])('a lone «%s» stays, says so and is not saved as «no figure»', async (sign) => {
    const { user, field, save, saved } = await openForm()
    await keyByKey(user, field, sign)
    await user.click(save)
    expect(await screen.findByText(t('common.notYetANumber'))).toBeInTheDocument()
    await waitFor(() => expect(field).toHaveValue(sign === '-' ? '-' : 'CHF .'))
    expect(field).toHaveFocus()
    expect(saved).not.toHaveBeenCalled()

    // Pressed again, it is refused again.
    await user.click(save)
    expect(saved).not.toHaveBeenCalled()

    await keyByKey(user, field, '7')
    expect(screen.queryByText(t('common.notYetANumber'))).not.toBeInTheDocument()
    await user.click(save)
    expect(saved).toHaveBeenCalledExactlyOnceWith(7)
  })

  it('emptied, it is saved without a figure', async () => {
    const { user, field, save, saved } = await openForm()
    await keyByKey(user, field, '-')
    await user.clear(field)
    await user.click(save)
    expect(saved).toHaveBeenCalledExactlyOnceWith('')
  })

  it('Enter with a lone «-» submits nothing and says why', async () => {
    const { user, field, saved } = await openForm()
    await keyByKey(user, field, '-')
    await user.keyboard('{Enter}')
    expect(screen.getByText(t('common.notYetANumber'))).toBeInTheDocument()
    expect(field).toHaveValue('-')
    expect(saved).not.toHaveBeenCalled()
  })

  it('left with Tab, the «-» stays beside its sentence', async () => {
    const { user, field } = await openForm()
    await keyByKey(user, field, '-')
    await user.tab()
    expect(await screen.findByText(t('common.notYetANumber'))).toBeInTheDocument()
    await waitFor(() => expect(field).toHaveValue('-'))
  })

  it('the sentence waits until the press that left the field is over: it moves nothing under the pointer', async () => {
    const { user, field } = await openForm()
    await keyByKey(user, field, '-')
    const elsewhere = screen.getByRole('button', { name: 'elsewhere' })
    await user.pointer({ keys: '[MouseLeft>]', target: elsewhere })
    expect(field).not.toHaveFocus()
    expect(screen.queryByText(t('common.notYetANumber'))).not.toBeInTheDocument()
    await user.pointer({ keys: '[/MouseLeft]', target: elsewhere })
    expect(await screen.findByText(t('common.notYetANumber'))).toBeInTheDocument()
  })

  it('«0.» is nothing to refuse', async () => {
    const { user, field, save, saved } = await openForm()
    await keyByKey(user, field, '0.')
    await user.click(save)
    expect(saved).toHaveBeenCalledExactlyOnceWith(0)
  })

  it('a whole figure refuses its decimals instead of dropping the point', async () => {
    const { user, field, save, saved } = await openForm({ whole: true })
    expect(await keyByKey(user, field, '0.5')).toEqual(['0', '0.', '0.5'])
    await user.click(save)
    expect(await screen.findByText(t('common.wholeNumber'))).toBeInTheDocument()
    expect(saved).not.toHaveBeenCalled()
    expect(await keyByKey(user, field, '5')).toEqual(['5'])
    await user.click(save)
    expect(saved).toHaveBeenCalledExactlyOnceWith(5)
  })
})

describe('useDraftFigure', () => {
  function openDraft(stored: string | null, whole = false) {
    const drafted: (number | '')[] = []
    let bring: (value: string) => void = () => {}
    function Draft() {
      const [value, setValue] = useState<string | null>(stored)
      bring = setValue
      const input = useDraftFigure(
        value,
        (figure) => {
          drafted.push(figure)
          setValue(figure === '' ? null : String(figure))
        },
        { whole },
      )
      return <NumberInput label="Figure" {...input.field()} />
    }
    renderWithProviders(<Draft />)
    return { drafted, bring: (value: string) => act(() => bring(value)), user: userEvent.setup(), field: screen.getByRole('textbox', { name: 'Figure' }) }
  }

  it('shows every beginning as typed, and the draft hears figures only', async () => {
    const { user, field, drafted } = openDraft('12.5')
    expect(field).toHaveValue('12.5')
    expect(await beginningsLost(user, field)).toEqual([])
    expect(drafted.every((figure) => figure === '' || Number.isFinite(figure))).toBe(true)
    expect(drafted.at(-1)).toBe('')
  })

  it('a fraction never reaches a whole figure of the draft', async () => {
    const { user, field, drafted } = openDraft(null, true)
    await keyByKey(user, field, '4.5')
    expect(drafted.at(-1)).toBe(4)
    fireEvent.blur(field)
    expect(await screen.findByText(t('common.wholeNumber'))).toBeInTheDocument()
    expect(field).toHaveAttribute('data-refused-entry')
  })

  it('a figure from outside replaces what the field shows', async () => {
    const { user, field, bring } = openDraft('100')
    await keyByKey(user, field, '-')
    bring('1100.00')
    expect(field).toHaveValue('1100')
  })
})
