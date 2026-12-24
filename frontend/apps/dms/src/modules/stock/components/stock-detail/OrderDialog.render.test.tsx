// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, screen } from '@testing-library/react'
import i18n from '../../../../i18n'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { pickSupplier, SUPPLIER, supplierSearchRoute } from '../../../../test/purchaseSupplier'
import { OrderDialog } from './OrderDialog'
import type { OrderedCar } from './useCarOrder'

// KAN-1265 PR 9a-2 (Anto, 24.12.2026, ruling e): «Bestellung erfassen» / «Bestellung ändern» — «Bestellt
// bei» (a contact picked), «Bestellt am», «Liefertermin» (a date, shown as its week); only what changed
// is sent, an emptied field as null, and a save that changes nothing says so and sends nothing.

const EMPTY: OrderedCar = { orderedFromContactId: null, orderedFromLabel: null, orderDate: null, expectedDelivery: null }
const FILLED: OrderedCar = {
  orderedFromContactId: 'c-amag', orderedFromLabel: 'AMAG Import AG', orderDate: '2026-11-03', expectedDelivery: '2027-01-25',
}

beforeEach(() => {
  installFakeBackend([supplierSearchRoute()])
})
afterEach(() => cleanup())

const t = (key: string) => i18n.t(key)
const dateField = (key: string) => screen.getByLabelText((n) => n.startsWith(t(key))) as HTMLInputElement
const submit = () => fireEvent.click(screen.getByRole('button', { name: t('stockDetail.order.submit') }))

describe('OrderDialog', () => {
  it('records a first order with all three fields, under «Bestellung erfassen»', async () => {
    const onSave = vi.fn().mockResolvedValue(undefined)
    const onClose = vi.fn()
    renderWithProviders(<OrderDialog opened order={EMPTY} onClose={onClose} onSave={onSave} />)

    expect(screen.getByRole('dialog', { name: t('stockDetail.order.record') })).toBeInTheDocument()
    await pickSupplier()
    fireEvent.change(dateField('stockDetail.order.fields.orderDate'), { target: { value: '2026-11-03' } })
    fireEvent.change(dateField('stockDetail.order.fields.expectedDelivery'), { target: { value: '2027-01-25' } })
    submit()

    await vi.waitFor(() => expect(onSave).toHaveBeenCalledTimes(1))
    expect(onSave.mock.calls[0][0]).toEqual({ orderedFromContactId: SUPPLIER.id, orderDate: '2026-11-03', expectedDelivery: '2027-01-25' })
    await vi.waitFor(() => expect(onClose).toHaveBeenCalled())
  })

  it('says the delivery appears as a calendar week, beside its label', () => {
    renderWithProviders(<OrderDialog opened order={EMPTY} onClose={() => {}} onSave={vi.fn()} />)

    expect(screen.getByText(t('stockDetail.order.fields.expectedDeliveryHint'))).toBeInTheDocument()
  })

  it('opens a filled order under «Bestellung ändern» and sends only what changed', async () => {
    const onSave = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(<OrderDialog opened order={FILLED} onClose={() => {}} onSave={onSave} />)

    expect(screen.getByRole('dialog', { name: t('stockDetail.order.change') })).toBeInTheDocument()
    expect(screen.getByTestId('order-supplier').textContent).toContain('AMAG Import AG')
    fireEvent.change(dateField('stockDetail.order.fields.expectedDelivery'), { target: { value: '2027-02-08' } })
    submit()

    await vi.waitFor(() => expect(onSave).toHaveBeenCalledTimes(1))
    expect(onSave.mock.calls[0][0]).toEqual({ expectedDelivery: '2027-02-08' })
  })

  it('sends an emptied date and a supplier taken away as null', async () => {
    const onSave = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(<OrderDialog opened order={FILLED} onClose={() => {}} onSave={onSave} />)

    fireEvent.change(dateField('stockDetail.order.fields.orderDate'), { target: { value: '' } })
    fireEvent.click(screen.getByRole('button', { name: t('stockDetail.purchase.supplier.change') }))
    submit()

    await vi.waitFor(() => expect(onSave).toHaveBeenCalledTimes(1))
    expect(onSave.mock.calls[0][0]).toEqual({ orderedFromContactId: null, orderDate: null })
  })

  it('says «Keine Änderungen» for a save that changes nothing, and sends nothing', async () => {
    const onSave = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(<OrderDialog opened order={FILLED} onClose={() => {}} onSave={onSave} />)

    submit()

    expect(await screen.findByText(t('common.noChanges'))).toBeInTheDocument()
    expect(onSave).not.toHaveBeenCalled()
  })

  it('says a refusal in the UI language and stays open', async () => {
    const onClose = vi.fn()
    renderWithProviders(<OrderDialog opened order={EMPTY} onClose={onClose} onSave={() => Promise.reject(new Error('boom'))} />)

    fireEvent.change(dateField('stockDetail.order.fields.orderDate'), { target: { value: '2026-11-03' } })
    submit()

    expect((await screen.findByRole('alert')).textContent).toBe(t('stockDetail.order.error'))
    expect(onClose).not.toHaveBeenCalled()
  })
})
