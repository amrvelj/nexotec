// @vitest-environment jsdom
import { useState } from 'react'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { InlineEditField } from '@nexotec/ui-kit'
import { afterEach, describe, expect, it, vi } from 'vitest'
import i18n from '../i18n'
import { installFakeBackend } from '../test/fakeBackend'
import { renderWithProviders } from '../test/renderWithProviders'
import { chfInlineEditor } from './chfInlineEditor'

// KAN-1797: an amount edited in place and left with only «-» or «.» was saved as no amount: the input takes
// the sign out as it is left. The list price and the credit limit are edited with this editor.

afterEach(async () => {
  await i18n.changeLanguage('de')
})

const editor = chfInlineEditor()
const LEAVE = ['Enter', 'a click elsewhere', 'Tab'] as const

function edit(stored = '42500.00') {
  installFakeBackend([])
  const onSave = vi.fn<(raw: string) => void>()
  function Field() {
    const [amount, setAmount] = useState(stored)
    return (
      <>
        <InlineEditField
          value={`Preis ${amount}`}
          editValue={amount}
          emptyLabel="–"
          editLabel="Preis bearbeiten"
          describeError={() => 'x'}
          renderEditor={editor}
          onSave={async (raw) => {
            onSave(raw)
            setAmount(raw)
          }}
        />
        <button type="button">daneben</button>
      </>
    )
  }
  renderWithProviders(<Field />)
  const user = userEvent.setup()
  const open = async () => {
    await user.click(screen.getByRole('button', { name: 'Preis bearbeiten' }))
    const input = screen.getByRole<HTMLInputElement>('textbox')
    await user.clear(input)
    return input
  }
  const leave = async (how: (typeof LEAVE)[number]) => {
    if (how === 'Enter') await user.keyboard('{Enter}')
    else if (how === 'Tab') await user.tab()
    else await user.click(screen.getByRole('button', { name: 'daneben' }))
  }
  return { user, open, leave, onSave }
}

describe('an amount edited in place (KAN-1797)', () => {
  it.each((['-', '.'] as const).flatMap((typed) => LEAVE.map((how) => [typed, how] as const)))(
    'a lone «%s» is refused at the field and saves nothing (%s); the amount typed next is saved',
    async (typed, how) => {
      const { user, open, leave, onSave } = edit()
      const input = await open()
      await user.keyboard(typed)
      await leave(how)
      expect(await screen.findByText('Noch keine gültige Zahl')).toBeInTheDocument()
      await waitFor(() => expect(input.value).toContain(typed))
      expect(onSave).not.toHaveBeenCalled()

      await user.click(input)
      await user.clear(input)
      await user.keyboard('12500.5')
      expect(screen.queryByText('Noch keine gültige Zahl')).toBeNull()
      await leave(how)
      expect(onSave).toHaveBeenCalledExactlyOnceWith('12500.5')
    },
  )

  it.each(LEAVE)('clearing the field on purpose still clears the amount (%s)', async (how) => {
    const { open, leave, onSave } = edit()
    await open()
    await leave(how)
    expect(onSave).toHaveBeenCalledExactlyOnceWith('')
  })

  it('a «-» typed and taken out again clears it as well', async () => {
    const { user, open, leave, onSave } = edit()
    await open()
    await user.keyboard('-{Backspace}')
    await leave('Tab')
    expect(onSave).toHaveBeenCalledExactlyOnceWith('')
  })

  it('Escape ends the edit with the amount it had', async () => {
    const { user, open, leave, onSave } = edit()
    await open()
    await user.keyboard('-')
    await leave('Enter')
    await user.keyboard('{Escape}')
    expect(screen.getByText('Preis 42500.00')).toBeInTheDocument()
    expect(onSave).not.toHaveBeenCalled()
  })
})
