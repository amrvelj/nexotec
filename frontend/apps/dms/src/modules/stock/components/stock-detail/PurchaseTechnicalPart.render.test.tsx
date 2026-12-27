// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { installFakeBackend, status, type FakeRoute } from '../../../../test/fakeBackend'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { beginningsLost, keyByKey } from '../../../../test/keyByKey'
import { confirmConfiguration, fillTakeOver, pickSupplier, supplierSearchRoute, TAKE_OVER_SENT } from '../../../../test/purchaseSupplier'
import { pickOptionWithoutOpening } from '../../../../test/pickOption'
import type { ConfigurationRead, EarlierOdometerRead } from '../../../../api/types'
import { configurationRead } from '../../../vehicle/test/configuratorFixtures'
import { CarPurchaseInPlace } from './CarPurchaseInPlace'

// KAN-1265 PR 12b (ADR-432; Anto, 25.12.2026, rulings bb, cc, ee, ii, jj): the purchase's «Technische
// Angaben» — the km and the keys needed to book, the km known before as the hint and a lower one said in
// amber and booked as typed, the Typenschein-Nr. saved to the configuration before the booking.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)

afterEach(async () => {
  cleanup()
  await i18n.changeLanguage('de')
})

function earlierRoute(read: EarlierOdometerRead): FakeRoute {
  return { method: 'GET', match: /^\/inventory\/stock-items\/item-1\/earlier-odometer$/, handler: () => read }
}

const kmField = () => screen.getByTestId('mileage-input') as HTMLInputElement
const textbox = (key: string) => screen.getByRole('textbox', { name: (n) => n.startsWith(t(key)) }) as HTMLInputElement
const keysField = () => screen.getByRole('textbox', { name: (n) => n.startsWith(t('stockDetail.purchase.technical.keyCount')) }) as HTMLInputElement
const submitButton = () => screen.getByRole('button', { name: t('stockDetail.purchase.inPlace.book') })
const part = () => document.querySelector<HTMLElement>('[data-purchase-part="technical"]')!
const tile = () =>
  screen.getByRole('button', { name: (n) => n.startsWith(t('stockDetail.purchase.inPlace.part.technical')) })

async function fillPurchase() {
  await pickSupplier()
  fireEvent.change(textbox('stockDetail.purchase.fields.purchasePrice'), { target: { value: '8000' } })
}

describe('CarPurchaseInPlace — «Technische Angaben» (KAN-1265 PR 12b)', () => {
  it('needs the km and the keys: what is open is said and nothing is sent until both are there', async () => {
    installFakeBackend([supplierSearchRoute()])
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={onSubmit} />)
    await fillPurchase()

    // Ruling ii: the km starts empty; the keys at 2, the tyres at «Sommerreifen montiert» (bb).
    expect(kmField().value).toBe('')
    expect(keysField().value).toBe('2')
    expect(screen.getByRole('textbox', { name: t('stockDetail.purchase.technical.tyres') })).toHaveValue(
      t('stockDetail.tyres.summer_mounted'),
    )
    expect(document.body).toHaveTextContent(t('stockDetail.purchase.inPlace.stillOpen', { fields: t('stockDetail.purchase.inPlace.open.odometerKm') }))
    expect(tile()).toHaveAttribute('data-part-state', 'open')
    expect(tile()).toHaveTextContent(t('stockDetail.purchase.technical.tileOpen'))
    fireEvent.click(submitButton())
    expect(within(part()).getByText(t('stockDetail.purchase.technical.missing.odometerKm'))).toBeInTheDocument()
    expect(kmField()).toHaveFocus()
    expect(onSubmit).not.toHaveBeenCalled()

    fireEvent.change(kmField(), { target: { value: '12.5' } })
    expect(document.body).toHaveTextContent(t('stockDetail.purchase.inPlace.open.odometerKmInvalid'))
    fireEvent.change(kmField(), { target: { value: "12'000'000" } })
    expect(document.body).toHaveTextContent(t('stockDetail.purchase.inPlace.open.odometerKmTooHigh', { limit: "9'999'999 km" }))
    expect(tile()).toHaveAttribute('data-part-state', 'open')
    keysField().focus()
    fireEvent.click(submitButton())
    expect(kmField()).toHaveFocus()
    fireEvent.change(kmField(), { target: { value: "42'000" } })
    fireEvent.change(keysField(), { target: { value: '' } })
    // Pressed once already: the bar says it red, «Es fehlt noch: …».
    expect(document.body).toHaveTextContent(t('stockDetail.purchase.inPlace.missing', { fields: t('stockDetail.purchase.inPlace.open.keyCount') }))
    fireEvent.click(submitButton())
    expect(onSubmit).not.toHaveBeenCalled()

    fireEvent.change(keysField(), { target: { value: '1' } })
    expect(tile()).toHaveAttribute('data-part-state', 'done')
    expect(tile()).toHaveTextContent("42'000 km")
    fireEvent.click(submitButton())
    await vi.waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    expect(onSubmit.mock.calls[0][0]).toMatchObject({ odometerKm: 42_000, keyCount: 1, tyres: 'summer_mounted' })
    expect(onSubmit.mock.calls[0][0]).not.toHaveProperty('takeOverCondition')
  })

  it('sends the tyres chosen and the condition, trimmed', async () => {
    installFakeBackend([supplierSearchRoute()])
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={onSubmit} />)
    await fillPurchase()
    fillTakeOver()
    fireEvent.click(screen.getByRole('textbox', { name: t('stockDetail.purchase.technical.tyres') }))
    await pickOptionWithoutOpening(t('stockDetail.tyres.summer_and_winter'))
    fireEvent.change(textbox('stockDetail.purchase.technical.condition'), { target: { value: '  Steinschlag Frontscheibe ' } })

    fireEvent.click(submitButton())
    await vi.waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    expect(onSubmit.mock.calls[0][0]).toMatchObject({
      ...TAKE_OVER_SENT,
      tyres: 'summer_and_winter',
      takeOverCondition: 'Steinschlag Frontscheibe',
    })
  })

  it('names the km known before as its hint, says a lower one in amber, and books it as typed (rulings ii, jj, cc)', async () => {
    installFakeBackend([supplierSearchRoute(), earlierRoute({ km: 1_200, source: 'recorded' })])
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={onSubmit} />)

    expect(await within(part()).findByText(t('stockDetail.purchase.technical.lastRecorded', { km: "1'200 km" }))).toBeInTheDocument()
    fireEvent.change(kmField(), { target: { value: '800' } })
    expect(screen.getByTestId('purchase-km-below')).toHaveTextContent(
      t('stockDetail.purchase.technical.belowRecorded', { km: "1'200 km" }),
    )
    // Never asked: the shared field's «Ja, … übernehmen» stays off.
    expect(screen.queryByTestId('mileage-below-last')).toBeNull()
    fireEvent.change(kmField(), { target: { value: '1200' } })
    expect(screen.queryByTestId('purchase-km-below')).toBeNull()
    fireEvent.change(kmField(), { target: { value: '800' } })

    await fillPurchase()
    fireEvent.click(submitButton())
    await vi.waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    expect(onSubmit.mock.calls[0][0]).toMatchObject({ odometerKm: 800 })
  })

  it('says a valuation\'s km as the valuation\'s', async () => {
    installFakeBackend([supplierSearchRoute(), earlierRoute({ km: 60_000, source: 'valuation' })])
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" tradeIn onClose={() => {}} onSubmit={async () => {}} />)

    await within(part()).findByText(t('stockDetail.purchase.technical.lastRecorded', { km: "60'000 km" }))
    fireEvent.change(kmField(), { target: { value: '55000' } })
    expect(screen.getByTestId('purchase-km-below')).toHaveTextContent(
      t('stockDetail.purchase.technical.belowValuation', { km: "60'000 km" }),
    )
  })

  it('reads the km «bei der Übernahme» on a new car and a trade-in, «heute» on a used one, as the board', () => {
    installFakeBackend([])
    const { unmount } = renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" used onClose={() => {}} onSubmit={async () => {}} />)
    expect(screen.getByRole('textbox', { name: (n) => n.startsWith(t('stockDetail.purchase.technical.kmToday')) })).toBeInTheDocument()
    unmount()
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" used tradeIn onClose={() => {}} onSubmit={async () => {}} />)
    expect(screen.getByRole('textbox', { name: (n) => n.startsWith(t('stockDetail.purchase.technical.kmTakeOver')) })).toBeInTheDocument()
  })

  it('has every sentence in the four languages', async () => {
    for (const lng of ['fr', 'it', 'en']) {
      await i18n.loadLanguages(lng)
      const fixed = i18n.getFixedT(lng)
      for (const key of ['intro', 'kmTakeOver', 'kmToday', 'typeApproval', 'keyCount', 'tyres', 'condition', 'tileOpen', 'typeApprovalFailed']) {
        expect(fixed(`stockDetail.purchase.technical.${key}`)).not.toBe(t(`stockDetail.purchase.technical.${key}`))
      }
      expect(fixed('stockDetail.purchase.technical.belowRecorded', { km: "1'200 km" })).toContain("1'200 km")
      expect(fixed('stockDetail.purchase.technical.belowValuation', { km: "1'200 km" })).toContain("1'200 km")
    }
  })
})

describe('CarPurchaseInPlace — the Typenschein-Nr. is the configuration\'s (ruling ee)', () => {
  function install(configuration: ConfigurationRead, patch: FakeRoute['handler'] = ({ body }) => ({ ...configuration, ...(body as object), version: configuration.version + 1 })) {
    return installFakeBackend([
      supplierSearchRoute(),
      { method: 'GET', match: /^\/configurations\/cfg-1$/, handler: () => configuration },
      { method: 'PATCH', match: /^\/configurations\/cfg-1$/, handler: patch },
    ])
  }

  it('is prefilled; a changed one is saved to the configuration first, «Konfiguration stimmt» kept, then booked', async () => {
    const configuration = configurationRead({ typeApprovalNumber: '1VA123', version: 3 })
    const order: string[] = []
    const backend = install(configuration, ({ body }) => {
      order.push('patch')
      return { ...configuration, ...(body as object), version: 4 }
    })
    const onSubmit = vi.fn().mockImplementation(async () => {
      order.push('booking')
    })
    renderWithProviders(
      <CarPurchaseInPlace stockItemId="item-1" configurationId="cfg-1" onEditConfiguration={() => {}} onClose={() => {}} onSubmit={onSubmit} />,
    )

    await vi.waitFor(() => expect(textbox('stockDetail.purchase.technical.typeApproval').value).toBe('1VA123'))
    await confirmConfiguration()
    fireEvent.change(textbox('stockDetail.purchase.technical.typeApproval'), { target: { value: ' 1VB456 ' } })
    fillTakeOver()
    await fillPurchase()
    fireEvent.click(submitButton())

    await vi.waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    expect(order).toEqual(['patch', 'booking'])
    const [patch] = backend.callsTo(/^\/configurations\/cfg-1$/, 'PATCH')
    expect(patch.body).toEqual({ typeApprovalNumber: '1VB456' })
    expect(patch.headers.get('If-Match')).toBe('3')
    // Never in the booking (rule 12).
    expect(onSubmit.mock.calls[0][0]).not.toHaveProperty('typeApprovalNumber')
  })

  it('a booking refused after the save keeps «Konfiguration stimmt»; the retry saves nothing again and sends the same', async () => {
    let current = configurationRead({ typeApprovalNumber: '1VA123', version: 3 })
    const backend = installFakeBackend([
      supplierSearchRoute(),
      { method: 'GET', match: /^\/configurations\/cfg-1$/, handler: () => current },
      {
        method: 'PATCH',
        match: /^\/configurations\/cfg-1$/,
        handler: ({ body }) => (current = { ...current, ...(body as object), version: current.version + 1 }),
      },
    ])
    const onSubmit = vi.fn().mockRejectedValueOnce(new Error('network')).mockResolvedValueOnce(undefined)
    renderWithProviders(
      <CarPurchaseInPlace stockItemId="item-1" configurationId="cfg-1" onEditConfiguration={() => {}} onClose={() => {}} onSubmit={onSubmit} />,
    )
    await vi.waitFor(() => expect(textbox('stockDetail.purchase.technical.typeApproval').value).toBe('1VA123'))
    await confirmConfiguration()
    fireEvent.change(textbox('stockDetail.purchase.technical.typeApproval'), { target: { value: '1VB456' } })
    fillTakeOver()
    await fillPurchase()
    fireEvent.click(submitButton())
    expect(await screen.findByRole('alert')).toBeInTheDocument()

    // The save moved the configuration to version 4; the tick pressed on version 3 holds.
    const confirm = screen.getByRole('button', { name: t('stockDetail.purchase.inPlace.configuration.confirm') })
    expect(confirm).toHaveAttribute('aria-pressed', 'true')
    expect(textbox('stockDetail.purchase.technical.typeApproval').value).toBe('1VB456')
    fireEvent.click(submitButton())
    await vi.waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(2))
    expect(backend.callsTo(/^\/configurations\/cfg-1$/, 'PATCH')).toHaveLength(1)
    expect(onSubmit.mock.calls[1][0]).toEqual(onSubmit.mock.calls[0][0])
  })

  it('a save refused as stale re-reads the configuration, takes the tick back and saves with its new version', async () => {
    let current = configurationRead({ typeApprovalNumber: null, version: 3 })
    let refuse = true
    const backend = installFakeBackend([
      supplierSearchRoute(),
      { method: 'GET', match: /^\/configurations\/cfg-1$/, handler: () => current },
      {
        method: 'PATCH',
        match: /^\/configurations\/cfg-1$/,
        handler: ({ body }) => {
          if (refuse) {
            refuse = false
            current = { ...current, version: 5 } // someone saved it meanwhile
            return status(409, { error: { code: 'conflict', message: 'stale', details: {} } })
          }
          return (current = { ...current, ...(body as object), version: current.version + 1 })
        },
      },
    ])
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(
      <CarPurchaseInPlace stockItemId="item-1" configurationId="cfg-1" onEditConfiguration={() => {}} onClose={() => {}} onSubmit={onSubmit} />,
    )
    await confirmConfiguration()
    fireEvent.change(textbox('stockDetail.purchase.technical.typeApproval'), { target: { value: '1VB456' } })
    fillTakeOver()
    await fillPurchase()
    fireEvent.click(submitButton())

    expect(await screen.findByText(t('stockDetail.purchase.technical.typeApprovalStale'))).toBeInTheDocument()
    expect(onSubmit).not.toHaveBeenCalled()
    const confirm = () => screen.getByRole('button', { name: t('stockDetail.purchase.inPlace.configuration.confirm') })
    await vi.waitFor(() => expect(confirm()).toHaveAttribute('aria-pressed', 'false'))
    expect(textbox('stockDetail.purchase.technical.typeApproval').value).toBe('1VB456')

    fireEvent.click(confirm())
    fireEvent.click(submitButton())
    await vi.waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    const patches = backend.callsTo(/^\/configurations\/cfg-1$/, 'PATCH')
    expect(patches.map((call) => call.headers.get('If-Match'))).toEqual(['3', '5'])
  })

  it('saves nothing when it stands as the configuration has it', async () => {
    const backend = install(configurationRead({ typeApprovalNumber: '1VA123' }))
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(
      <CarPurchaseInPlace stockItemId="item-1" configurationId="cfg-1" onEditConfiguration={() => {}} onClose={() => {}} onSubmit={onSubmit} />,
    )
    await vi.waitFor(() => expect(textbox('stockDetail.purchase.technical.typeApproval').value).toBe('1VA123'))
    await confirmConfiguration()
    fillTakeOver()
    await fillPurchase()
    fireEvent.click(submitButton())

    await vi.waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    expect(backend.callsTo(/^\/configurations\/cfg-1$/, 'PATCH')).toEqual([])
  })

  it('a refused save books nothing and says so; the entries stay', async () => {
    install(configurationRead({ typeApprovalNumber: null }), () => status(409, { error: { code: 'conflict', message: 'stale', details: {} } }))
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(
      <CarPurchaseInPlace stockItemId="item-1" configurationId="cfg-1" onEditConfiguration={() => {}} onClose={() => {}} onSubmit={onSubmit} />,
    )
    await confirmConfiguration()
    fireEvent.change(textbox('stockDetail.purchase.technical.typeApproval'), { target: { value: '1VB456' } })
    fillTakeOver()
    await fillPurchase()
    fireEvent.click(submitButton())

    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(onSubmit).not.toHaveBeenCalled()
    expect(textbox('stockDetail.purchase.technical.typeApproval').value).toBe('1VB456')
    expect(kmField().value).toBe("42'000")
  })

  it('is read-only for a role that may not change the configuration, and absent on a car without one', async () => {
    install(configurationRead({ typeApprovalNumber: '1VA123' }))
    const { unmount } = renderWithProviders(
      <CarPurchaseInPlace stockItemId="item-1" configurationId="cfg-1" onClose={() => {}} onSubmit={async () => {}} />,
    )
    await vi.waitFor(() => expect(textbox('stockDetail.purchase.technical.typeApproval').value).toBe('1VA123'))
    expect(textbox('stockDetail.purchase.technical.typeApproval')).toHaveAttribute('readonly')
    unmount()

    // A car a contract reserves: «Konfiguration ändern» is offered but disabled, so the number is not typed either.
    const reserved = renderWithProviders(
      <CarPurchaseInPlace
        stockItemId="item-1"
        configurationId="cfg-1"
        onEditConfiguration={() => {}}
        editConfigurationDisabledReason="reserved"
        onClose={() => {}}
        onSubmit={async () => {}}
      />,
    )
    await vi.waitFor(() => expect(textbox('stockDetail.purchase.technical.typeApproval').value).toBe('1VA123'))
    expect(textbox('stockDetail.purchase.technical.typeApproval')).toHaveAttribute('readonly')
    reserved.unmount()

    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={async () => {}} />)
    expect(screen.queryByRole('textbox', { name: (n) => n.startsWith(t('stockDetail.purchase.technical.typeApproval')) })).toBeNull()
  })
})

describe('CarPurchaseInPlace — its figures keep what is typed (KAN-1652)', () => {
  it('price and additional costs key by key; a lone «-» in either sends nothing', async () => {
    installFakeBackend([supplierSearchRoute()])
    const user = userEvent.setup()
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={onSubmit} />)
    await pickSupplier()
    fillTakeOver()
    const price = textbox('stockDetail.purchase.fields.purchasePrice')
    const costs = textbox('stockDetail.purchase.fields.additionalCosts')
    expect(await beginningsLost(user, price, { prefix: 'CHF ' })).toEqual([])
    fireEvent.click(submitButton())
    expect(screen.getByText(t('stockDetail.purchase.missing.purchasePrice'))).toBeInTheDocument()
    await keyByKey(user, price, '8000,5')
    // The costs may stay empty: a lone «-» in them is refused, not booked as none.
    expect(await beginningsLost(user, costs, { prefix: 'CHF ' })).toEqual([])
    await user.click(submitButton())
    expect(await screen.findByText(t('common.notYetANumber'))).toBeInTheDocument()
    expect(onSubmit).not.toHaveBeenCalled()

    await keyByKey(user, costs, '0.5')
    await user.click(submitButton())
    await vi.waitFor(() => expect(onSubmit).toHaveBeenCalledOnce())
    expect(onSubmit.mock.calls[0][0]).toMatchObject({ purchasePrice: '8000.5', additionalCosts: '0.5' })
  })

  it('the keys refuse «1.5» instead of making it 15', async () => {
    installFakeBackend([supplierSearchRoute()])
    const user = userEvent.setup()
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={onSubmit} />)
    await pickSupplier()
    // Typed, not `fireEvent.change`: that has the caret set into the price a moment later.
    await keyByKey(user, textbox('stockDetail.purchase.fields.purchasePrice'), '8000')
    fillTakeOver()
    expect(await keyByKey(user, keysField(), '1.5')).toEqual(['1', '1.', '1.5'])
    await user.click(submitButton())
    expect(within(part()).getByText(t('stockDetail.purchase.technical.missing.keyCount', { max: 20 }))).toBeInTheDocument()
    expect(onSubmit).not.toHaveBeenCalled()
  })
})
