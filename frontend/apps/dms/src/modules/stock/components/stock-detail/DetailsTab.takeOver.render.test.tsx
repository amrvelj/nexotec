// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MantineProvider } from '@mantine/core'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { AuthProvider } from '../../../../auth/AuthContext'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { testTheme } from '../../../../test/testTheme'
import i18n from '../../../../i18n'
import { TranslatedOverlayProvider } from '../../../../test/TranslatedOverlayProvider'
import { DetailsTab } from './DetailsTab'
import type { TakeOverPatch } from './TakeOverFactRows'
import type { StockItemRead } from '../../../../api/types'

// KAN-872: the tab asks the session whether the trade-in's valuation may be read.
beforeEach(() => {
  installFakeBackend([])
})

// KAN-1265 PR 12c (Anto, 25./26.12.2026, rulings dd, ll, mm): a bought car's «Einkauf» card shows the take-over
// facts the booking recorded, each changed in place on its own; the «Kilometerstand» says, in amber, that the
// booking went below the km known before while the car's km stays below it.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const NOW = '2026-12-26T09:00:00Z'
const BOUGHT: StockItemRead = {
  id: 's1', stockNumber: 'S-000004', vehicleLabel: 'Skoda Kodiaq', vin: 'TMBJJ7NS0P8000001', vehicleId: null,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', ageingBucket: 'green',
  odometerKm: 48500, listPrice: null, effectivePrice: null, basePrice: null, bodyStyle: null,
  exteriorColour: null, firstRegistrationDate: '2021-04-01', inStockAt: NOW, leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, isInvoiceable: true,
  locationId: null, locationLabel: null, notionalInputTaxAmount: null, notionalInputTaxApplicable: false,
  notionalInputTaxOverridden: false, notionalInputTaxRate: null, orderDate: null, expectedDelivery: null,
  pipelineRef: null, purchaseDate: '2026-12-20', purchaseInvoiceRef: null, purchasePrice: '21500.00', supplierIsVatRegistered: false,
  supplierContactId: null, supplierLabel: 'Hans Muster', valuationRefAmount: null, valuationRefId: null, valuationRefSource: null,
  valuationRefValuedAt: null, createdAt: NOW, updatedAt: NOW, version: 4,
  keyCount: 2, tyres: 'summer_mounted', takeOverCondition: 'Steinschlag Frontscheibe',
}

function renderTab({
  item = BOUGHT,
  onSaveTakeOver = vi.fn(async (_patch: TakeOverPatch) => {}),
  canRecordPurchase = true,
}: { item?: StockItemRead; onSaveTakeOver?: ((patch: TakeOverPatch) => Promise<void>) | null; canRecordPurchase?: boolean } = {}) {
  render(
    <MemoryRouter>
      <MantineProvider theme={testTheme} env="test">
        <QueryClientProvider client={new QueryClient()}>
          <AuthProvider>
            <TranslatedOverlayProvider>
              <DetailsTab part="overview"
                item={item}
                locale="de-CH"
                onSaveField={vi.fn(async () => {})}
                onSaveTakeOver={onSaveTakeOver ?? undefined}
                onReload={vi.fn()}
                canRecordPurchase={canRecordPurchase}
              />
            </TranslatedOverlayProvider>
          </AuthProvider>
        </QueryClientProvider>
      </MantineProvider>
    </MemoryRouter>,
  )
  return onSaveTakeOver
}

const editOf = (key: string) => ({ name: t('common.editField', { field: t(key) }) })
// KAN-1265 PR 14b: the «Einkauf» card is open on «Übersicht», no fold to open.
const openPurchase = (_user: ReturnType<typeof userEvent.setup>) => screen.findByTestId('car-purchase-card')

describe('DetailsTab — the take-over facts on the «Einkauf» card (KAN-1265 PR 12c)', () => {
  it('shows the keys, the tyres and the condition the booking recorded', async () => {
    const user = userEvent.setup()
    renderTab()
    await openPurchase(user)
    expect(screen.getByText(t('stockDetail.purchase.technical.keyCount'))).toBeInTheDocument()
    expect(screen.getByRole('button', editOf('stockDetail.purchase.technical.keyCount'))).toHaveTextContent('2')
    expect(screen.getByRole('button', editOf('stockDetail.purchase.technical.tyres'))).toHaveTextContent(
      t('stockDetail.tyres.summer_mounted'),
    )
    expect(screen.getByTestId('take-over-condition')).toHaveTextContent('Steinschlag Frontscheibe')
  })

  it('changes the keys on their own, and refuses a count outside 0 to 20 or none at the field', async () => {
    const user = userEvent.setup()
    const onSave = renderTab()!
    await openPurchase(user)
    await user.click(screen.getByRole('button', editOf('stockDetail.purchase.technical.keyCount')))
    const field = screen.getByRole('textbox', { name: t('stockDetail.purchase.technical.keyCount') })

    await user.clear(field)
    await user.type(field, '21{Enter}')
    expect(screen.getByText(t('stockDetail.purchase.technical.missing.keyCount', { max: 20 }))).toBeInTheDocument()
    await user.clear(field)
    await user.keyboard('{Enter}') // the keys cannot be cleared
    expect(screen.getByText(t('stockDetail.purchase.technical.missing.keyCount', { max: 20 }))).toBeInTheDocument()
    expect(onSave).not.toHaveBeenCalled()

    await user.type(field, '1{Enter}')
    await waitFor(() => expect(onSave).toHaveBeenCalledWith({ keyCount: 1 }))
    expect(onSave).toHaveBeenCalledTimes(1)
  })

  it('sends nothing for a value left as it stands', async () => {
    const user = userEvent.setup()
    const onSave = renderTab()!
    await openPurchase(user)
    await user.click(screen.getByRole('button', editOf('stockDetail.purchase.technical.keyCount')))
    await user.keyboard('{Enter}')
    await waitFor(() => expect(screen.queryByRole('textbox', { name: t('stockDetail.purchase.technical.keyCount') })).toBeNull())
    expect(onSave).not.toHaveBeenCalled()
  })

  it('changes the tyres to another of the three', async () => {
    const user = userEvent.setup()
    const onSave = renderTab()!
    await openPurchase(user)
    await user.click(screen.getByRole('button', editOf('stockDetail.purchase.technical.tyres')))
    await user.click(screen.getByRole('textbox', { name: t('stockDetail.purchase.technical.tyres') }))
    await user.click(await screen.findByRole('option', { name: t('stockDetail.tyres.summer_and_winter') }))
    await waitFor(() => expect(onSave).toHaveBeenCalledWith({ tyres: 'summer_and_winter' }))
  })

  it.each([
    ['clears the condition with a blank text', '   ', null],
    ['sends the condition trimmed, keeping its lines', '  Kratzer hinten{Shift>}{Enter}{/Shift}Delle Tür  ', 'Kratzer hinten\nDelle Tür'],
  ])('%s', async (_case, typed, sent) => {
    const user = userEvent.setup()
    const onSave = renderTab()!
    await openPurchase(user)
    await user.click(screen.getByRole('button', editOf('stockDetail.purchase.takeOver.condition')))
    const field = screen.getByRole('textbox', { name: t('stockDetail.purchase.takeOver.condition') })
    await user.clear(field)
    await user.type(field, typed)
    await user.tab()
    await waitFor(() => expect(onSave).toHaveBeenCalledWith({ takeOverCondition: sent }))
  })

  it('takes Enter as a new line in the condition and saves on Ctrl+Enter', async () => {
    const user = userEvent.setup()
    const onSave = renderTab()!
    await openPurchase(user)
    await user.click(screen.getByRole('button', editOf('stockDetail.purchase.takeOver.condition')))
    const field = screen.getByRole('textbox', { name: t('stockDetail.purchase.takeOver.condition') })
    await user.clear(field)
    await user.type(field, 'Kratzer{Enter}Delle')
    expect(onSave).not.toHaveBeenCalled()
    expect(field).toHaveValue('Kratzer\nDelle')
    await user.keyboard('{Control>}{Enter}{/Control}')
    await waitFor(() => expect(onSave).toHaveBeenCalledWith({ takeOverCondition: 'Kratzer\nDelle' }))
  })

  it('refuses a condition above 2000 characters at the field', async () => {
    const user = userEvent.setup()
    const onSave = renderTab()!
    await openPurchase(user)
    await user.click(screen.getByRole('button', editOf('stockDetail.purchase.takeOver.condition')))
    const field = screen.getByRole('textbox', { name: t('stockDetail.purchase.takeOver.condition') })
    await user.clear(field)
    await user.click(field)
    await user.paste('x'.repeat(2001))
    await user.tab()
    expect(await screen.findByText(t('stockDetail.purchase.takeOver.conditionTooLong', { max: 2000 }))).toBeInTheDocument()
    expect(onSave).not.toHaveBeenCalled()
  })

  it.each([
    ['a role that may not book the purchase', { canRecordPurchase: false }],
    ['a page that passes no save', { onSaveTakeOver: null }],
  ])('reads the rows without the pencil for %s', async (_case, props) => {
    const user = userEvent.setup()
    renderTab(props)
    await openPurchase(user)
    expect(screen.getByText(t('stockDetail.purchase.technical.keyCount'))).toBeInTheDocument()
    expect(screen.queryByRole('button', editOf('stockDetail.purchase.technical.keyCount'))).toBeNull()
    expect(screen.queryByRole('button', editOf('stockDetail.purchase.technical.tyres'))).toBeNull()
    expect(screen.queryByRole('button', editOf('stockDetail.purchase.takeOver.condition'))).toBeNull()
  })

  it('shows «nicht gesetzt» in each row for a car booked before the take-over facts existed', async () => {
    const user = userEvent.setup()
    renderTab({ item: { ...BOUGHT, keyCount: null, tyres: null, takeOverCondition: null } })
    await openPurchase(user)
    for (const key of ['stockDetail.purchase.technical.keyCount', 'stockDetail.purchase.technical.tyres', 'stockDetail.purchase.takeOver.condition']) {
      expect(screen.getByRole('button', editOf(key))).toHaveTextContent(t('common.notSet'))
    }
  })
})

describe('DetailsTab — the amber note at the km (KAN-1265 PR 12c, rulings jj, mm)', () => {
  it.each([
    ['recorded', 'stockDetail.purchase.takeOver.odometerBelowRecorded'],
    ['valuation', 'stockDetail.purchase.takeOver.odometerBelowValuation'],
  ] as const)('says the higher km from the %s while the car stays below it', (source, key) => {
    renderTab({ item: { ...BOUGHT, odometerBelowEarlier: { earlierKm: 52000, source } } })
    expect(screen.getByTestId('stock-detail-km-below-earlier')).toHaveTextContent(t(key, { km: "52'000 km" }))
  })

  it('shows none once the server no longer marks the car', () => {
    renderTab({ item: { ...BOUGHT, odometerBelowEarlier: null } })
    expect(screen.queryByTestId('stock-detail-km-below-earlier')).toBeNull()
  })
})
