// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import type { PartsSupplierRead } from '../../../api/types'
import { installFakeBackend } from '../../../test/fakeBackend'
import { keyByKey } from '../../../test/keyByKey'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { SupplierDialog } from './SupplierDialog'

// KAN-1810: the return days take 1 to 3650 on the server; the field named no bounds, so a user heard of
// them only after saving. Now the field names them once it is left, and the dialog sends nothing.
// Hardcoded sentences, not i18n.t(): a key missing from both sides must fail here.

afterEach(async () => {
  await i18n.changeLanguage('de')
})

const SUPPLIER: PartsSupplierRead = {
  contactId: 'contact-1', name: 'Autoteile Muster AG', isSupplier: true, accountNumber: null, deliveryTimes: null,
  orderCutoff: null, orderEmail: null, shopUrl: null, returnDays: 30, oldPartsReturnDays: null, version: 3,
}

const refusedWith = (field: HTMLElement) =>
  within(field.closest('.mantine-InputWrapper-root') as HTMLElement).queryByRole('alert')?.textContent ?? null

const LANGUAGES = [
  ['de', "Muss zwischen 1 und 3'650 liegen"],
  ['fr', "Doit être compris entre 1 et 3'650"],
  ['it', "Deve essere compreso tra 1 e 3'650"],
  ['en', "Must be between 1 and 3'650"],
] as const

describe.each(LANGUAGES)('the return days outside 1 to 3650, in %s (KAN-1810)', (language, sentence) => {
  it.each([
    ['returnDays', '4000'],
    ['oldPartsReturnDays', '0'],
  ])('%s %s is refused at the field and not saved', async (key, typed) => {
    await i18n.changeLanguage(language)
    const backend = installFakeBackend([])
    renderWithProviders(<SupplierDialog opened supplier={SUPPLIER} onClose={vi.fn()} onSaved={vi.fn()} onReload={vi.fn()} />)
    const user = userEvent.setup()
    const field = await screen.findByRole('textbox', { name: i18n.t(`parts.supplier.${key}`) })
    await user.clear(field)
    await keyByKey(user, field, typed)
    await user.tab()

    expect(field).toHaveValue(typed)
    expect(refusedWith(field)).toBe(sentence)
    await user.click(screen.getByRole('button', { name: i18n.t('common.save') }))
    expect(backend.callsTo(/\/parts\/suppliers\//, 'PATCH')).toHaveLength(0)
  })
})

describe('the return days inside their bounds (KAN-1810)', () => {
  it('3650 is taken and sent', async () => {
    const backend = installFakeBackend([
      { method: 'PATCH', match: /\/parts\/suppliers\/contact-1$/, handler: () => ({ ...SUPPLIER, returnDays: 3650, version: 4 }) },
    ])
    const onSaved = vi.fn()
    renderWithProviders(<SupplierDialog opened supplier={SUPPLIER} onClose={vi.fn()} onSaved={onSaved} onReload={vi.fn()} />)
    const user = userEvent.setup()
    const field = await screen.findByRole('textbox', { name: i18n.t('parts.supplier.returnDays') })
    await user.clear(field)
    await keyByKey(user, field, '3650')
    await user.tab()

    expect(refusedWith(field)).toBeNull()
    await user.click(screen.getByRole('button', { name: i18n.t('common.save') }))
    await vi.waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(backend.callsTo(/\/parts\/suppliers\//, 'PATCH')).toHaveLength(1)
  })
})
