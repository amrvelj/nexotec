// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useOverlay } from '@nexotec/ui-kit'
import i18n from '../../../../i18n'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { supplierSearchRoute } from '../../../../test/purchaseSupplier'
import { CarPurchaseInPlace } from './CarPurchaseInPlace'

// KAN-1045 (ADR-401) — leaving the purchase asks «Eingaben verwerfen?» also when the only thing
// typed is a date still in its field, or one the field refuses: the page does not hold it yet.

beforeEach(() => {
  installFakeBackend([supplierSearchRoute()])
})

const t = (key: string) => i18n.t(key)
const dateField = () => screen.findByLabelText(t('stockDetail.purchase.fields.purchaseDate'), { exact: false })
const question = () => screen.queryByRole('dialog', { name: t('common.discardQuestion.title') })
const cancel = () => screen.getByRole('button', { name: t('common.cancel') })

function InOverlay({ onClosed }: { onClosed: () => void }) {
  const overlay = useOverlay()
  const push = () =>
    overlay.push({
      key: 'car',
      content: <CarPurchaseInPlace stockItemId="s-1" onClose={() => {}} onSubmit={async () => {}} closeOverlay={overlay.pop} />,
      onClose: onClosed,
    })
  return (
    <button type="button" onClick={push}>
      open car
    </button>
  )
}

describe('CarPurchaseInPlace — «Eingaben verwerfen?» and a date the page does not hold yet (KAN-1045)', () => {
  it.each([
    ['a whole date', '01.12.2025'],
    ['a half-typed date', '01.12'],
  ])('in an overlay, %s: Escape asks, and «Weiter bearbeiten» keeps it', async (_, typed) => {
    const user = userEvent.setup()
    const onClosed = vi.fn()
    renderWithProviders(<InOverlay onClosed={onClosed} />)
    await user.click(screen.getByRole('button', { name: 'open car' }))
    const field = await dateField()
    await user.clear(field)
    await user.type(field, typed)
    await user.keyboard('{Escape}')
    await user.click(await screen.findByRole('button', { name: t('common.discardQuestion.keep') }))
    await waitFor(() => expect(question()).toBeNull())
    expect(field).toHaveValue(typed)
    expect(onClosed).not.toHaveBeenCalled()
  })

  it('in an overlay, nothing typed: Escape closes at once', async () => {
    const user = userEvent.setup()
    const onClosed = vi.fn()
    renderWithProviders(<InOverlay onClosed={onClosed} />)
    await user.click(screen.getByRole('button', { name: 'open car' }))
    await user.click(await dateField())
    await user.keyboard('{Escape}')
    expect(question()).toBeNull()
    expect(onClosed).toHaveBeenCalledTimes(1)
  })

  it('on the page, a refused date: «Abbrechen» asks, and «Verwerfen» closes', async () => {
    const user = userEvent.setup()
    const onClose = vi.fn()
    renderWithProviders(<CarPurchaseInPlace stockItemId="s-1" onClose={onClose} onSubmit={async () => {}} />)
    const field = await dateField()
    await user.type(field, '{Backspace}')
    await user.click(cancel())
    expect(field).toHaveAccessibleDescription(t('common.dateInput.invalid'))
    expect(onClose).not.toHaveBeenCalled()
    await user.click(await screen.findByRole('button', { name: t('common.discardQuestion.discard') }))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('on the page, nothing typed: «Abbrechen» closes at once', async () => {
    const user = userEvent.setup()
    const onClose = vi.fn()
    renderWithProviders(<CarPurchaseInPlace stockItemId="s-1" onClose={onClose} onSubmit={async () => {}} />)
    await dateField()
    await user.click(cancel())
    expect(question()).toBeNull()
    expect(onClose).toHaveBeenCalledTimes(1)
  })
})
