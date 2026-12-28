// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { useState } from 'react'
import { act, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ChfInput, FormDialog, NumberInput } from '@nexotec/ui-kit'
import i18n from '../i18n'
import { installFakeBackend } from '../test/fakeBackend'
import { renderWithProviders } from '../test/renderWithProviders'

// KAN-1718 — what a number field says when it does not take a pasted text, in the user's language, and that a
// form with such a field sends nothing. Which text is refused: the kit's `pastedFigure.test.ts`.

afterEach(async () => {
  await act(async () => void (await i18n.changeLanguage('de')))
})

async function form() {
  installFakeBackend([])
  const user = userEvent.setup()
  const sent: unknown[] = []
  function Form() {
    const [price, setPrice] = useState<number | string>(6500)
    const [count, setCount] = useState<number | string>(3)
    return (
      <FormDialog opened onClose={() => {}} title="Preis" submitLabel="Speichern" cancelLabel="Abbrechen" onSubmit={() => void sent.push({ price, count })}>
        <ChfInput label="Preis" value={price} onChange={setPrice} />
        <NumberInput label="Anzahl" value={count} onChange={setCount} min={0} decimalScale={0} />
      </FormDialog>
    )
  }
  renderWithProviders(<Form />)
  const paste = async (label: string, text: string) => {
    const input = (await screen.findByRole('textbox', { name: label })) as HTMLInputElement
    await user.click(input)
    input.select()
    await user.paste(text)
  }
  return { user, paste, sent }
}

describe('a pasted text a number field does not take (KAN-1718)', () => {
  it('says why beside the field', async () => {
    const { user, paste } = await form()
    await paste('Preis', '12,500')
    expect(screen.getByRole('alert')).toHaveTextContent("«12,500» kann 12.5 oder 12'500 heissen und wurde nicht übernommen. Bitte eintippen.")
    await paste('Preis', 'EUR 500')
    expect(screen.getByRole('alert')).toHaveTextContent('Der eingefügte Text ist keine eindeutige Zahl und wurde nicht übernommen. Bitte eintippen.')
    await paste('Preis', '500.–')
    expect(screen.queryByRole('alert')).toBeNull()
    // KAN-1714: a clear figure goes in, and is refused with the bound of the field once that is left.
    await paste('Anzahl', '-5')
    await user.tab()
    expect(screen.getByRole('alert')).toHaveTextContent('Darf nicht tiefer als 0 sein')
    expect(screen.getByRole('textbox', { name: 'Anzahl' })).toHaveValue('-5')
    await paste('Anzahl', '2,5')
    expect(screen.getByRole('alert')).toHaveTextContent('Nur ganze Zahlen')
  })

  it.each([
    ['fr', "« 12,500 » peut signifier 12.5 ou 12'500"],
    ['it', "«12,500» può significare 12.5 o 12'500"],
    ['en', "“12,500” can mean 12.5 or 12'500"],
  ])('says it in %s', async (language, sentence) => {
    await i18n.loadLanguages(language)
    await i18n.changeLanguage(language)
    const { paste } = await form()
    await paste('Preis', '12,500')
    expect(screen.getByRole('alert')).toHaveTextContent(sentence)
  })

  it('the form is not sent with the old amount: the button goes back to the field', async () => {
    const { user, paste, sent } = await form()
    await paste('Preis', '12,500')
    await user.click(screen.getByRole('button', { name: 'Speichern' }))
    expect(sent).toEqual([])
    expect(screen.getByRole('textbox', { name: 'Preis' })).toHaveFocus()
    await paste('Preis', "12'500.–")
    await user.click(screen.getByRole('button', { name: 'Speichern' }))
    expect(sent).toEqual([{ price: 12500, count: 3 }])
  })
})
