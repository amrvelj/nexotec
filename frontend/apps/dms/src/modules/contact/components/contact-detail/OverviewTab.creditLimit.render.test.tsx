// @vitest-environment jsdom
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { contact } from '../../../../test/fixtures'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { OverviewTab } from './OverviewTab'

// KAN-1797: the credit limit edited in place and left with only «-» was saved as no limit.

async function editLimit() {
  installFakeBackend([{ match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [] }) }])
  const onSaveField = vi.fn(async () => {})
  const save = vi.fn(async () => {})
  renderWithProviders(
    <OverviewTab
      contact={contact({ creditLimit: '5000.00' })}
      phones={[]}
      emails={[]}
      onSaveField={onSaveField}
      isConflict={() => false}
      onReload={vi.fn()}
      onSaveAddress={save}
      onCreatePhone={save}
      onUpdatePhone={save}
      onDeletePhone={save}
      onCreateEmail={save}
      onUpdateEmail={save}
      onDeleteEmail={save}
      countryOptions={[]}
      locale="de-CH"
    />,
  )
  const user = userEvent.setup()
  await user.click(await screen.findByText("CHF 5'000.00"))
  await waitFor(() => expect((document.activeElement as HTMLInputElement).value).toMatch(/^CHF 5'000/))
  await user.clear(document.activeElement!)
  return { user, onSaveField }
}

describe('the credit limit edited in place', () => {
  it.each([
    ['-', 'Noch keine gültige Zahl'],
    ['.', 'Noch keine gültige Zahl'],
    ['-500', 'Darf nicht tiefer als CHF 0.00 sein'],
  ])('«%s» is refused at the field, and nothing is saved', async (typed, sentence) => {
    const { user, onSaveField } = await editLimit()
    await user.keyboard(typed)
    await user.tab()
    expect(await screen.findByText(sentence)).toBeInTheDocument()
    expect(onSaveField).not.toHaveBeenCalled()
  })

  it('emptied, the limit is cleared', async () => {
    const { user, onSaveField } = await editLimit()
    await user.keyboard('{Enter}')
    await waitFor(() => expect(onSaveField).toHaveBeenCalledExactlyOnceWith({ creditLimit: null }))
  })
})
