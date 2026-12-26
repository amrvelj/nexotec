// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import type { StockItemPage, StockItemRead } from '../../../api/types'
import { StockListPage } from './StockListPage'

// jsdom has no layout: render every row (the shim the columns tests use).
vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize()
    return {
      getVirtualItems: () => Array.from({ length: count }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
    }
  },
}))

const NOW = '2026-12-25T09:00:00Z'
const car = (over: Partial<StockItemRead>): StockItemRead => ({
  id: 's6', stockNumber: 'S-000006', vehicleLabel: 'VW Golf VIII 1.5 eTSI Style DSG', vin: 'WVWZZZ1KZ00000001', vehicleId: 'v1',
  plate: null, fuelType: null, transmission: null, powerPs: null,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', ageingBucket: 'green',
  odometerKm: 12500, listPrice: null, effectivePrice: null, basePrice: null, bodyStyle: 'sedan', exteriorColour: 'Delfingrau',
  firstRegistrationDate: '2021-04-01', inStockAt: NOW, leftStockAt: null, isInvoiceable: true,
  locationId: null, locationLabel: null, createdAt: NOW, updatedAt: NOW, version: 1,
  ...over,
}) as StockItemRead
// A car without a configuration keeps the text it was given.
const OWN_TEXT = car({ id: 's7', stockNumber: 'S-000007', bodyStyle: 'Kastenwagen lang', exteriorColour: 'Weiss' })
const page = (items: StockItemRead[]): StockItemPage => ({ items, nextCursor: null, total: items.length, totalIsEstimate: false })

const body = (valueCode: string, labels: [string, string, string, string], sortOrder: number) => ({
  id: `body-${valueCode}`, listCode: 'body_style', valueCode, labelDe: labels[0], labelFr: labels[1], labelIt: labels[2],
  labelEn: labels[3], sortOrder, active: true, version: 1, createdAt: NOW, updatedAt: NOW, createdBy: null, updatedBy: null,
})
const BODY_STYLES = {
  match: /\/reference-data\/body_style$/,
  handler: () => ({
    items: [
      body('sedan', ['Limousine', 'Berline', 'Berlina', 'Sedan'], 1),
      body('estate', ['Kombi', 'Break', 'Station wagon', 'Estate'], 2),
    ],
    nextCursor: null,
  }),
}
const column = (key: string) => i18n.t(`stockList.columns.${key}`)

afterEach(async () => {
  window.localStorage.clear()
  await i18n.changeLanguage('de')
})

// KAN-1310: a configured car's colour and body are its configuration's — the body a reference code,
// shown as its label in the UI language and filtered by ticking.
describe('StockListPage — Aussenfarbe and Karosserie (KAN-1310)', () => {
  it.each([
    ['de', 'Limousine'],
    ['fr', 'Berline'],
    ['it', 'Berlina'],
    ['en', 'Sedan'],
  ])('shows the colour and the body as a word in %s, a typed body as typed', async (language, word) => {
    await i18n.changeLanguage(language)
    installFakeBackend([
      BODY_STYLES,
      { match: /^\/inventory\/stock-items$/, handler: (): StockItemPage => page([car({}), OWN_TEXT]) },
    ])
    renderWithProviders(<StockListPage />, { route: '/stock' })
    await screen.findByText('S-000006')
    // Shown by itself as the width allows (KAN-1205); jsdom has no width, so it is on screen.
    expect(screen.getByRole('columnheader', { name: new RegExp(`^${column('bodyStyle')}`) })).toBeInTheDocument()

    const configured = within(screen.getByRole('row', { name: /S-000006/ }))
    expect(await configured.findByText(word)).toBeInTheDocument()
    expect(configured.getByText('Delfingrau')).toBeInTheDocument()
    expect(configured.queryByText('sedan')).toBeNull()
    expect(within(screen.getByRole('row', { name: /S-000007/ })).getByText('Kastenwagen lang')).toBeInTheDocument()
  })

  it('filters «Karosserie» by ticking the list, sent as the code', async () => {
    const backend = installFakeBackend([
      BODY_STYLES,
      { match: /^\/inventory\/stock-items$/, handler: (): StockItemPage => page([car({})]) },
    ])
    renderWithProviders(<StockListPage />, { route: '/stock' })
    await screen.findByText('S-000006')

    await userEvent.click(screen.getByRole('button', { name: i18n.t('common.gridToolbar.filter') }))
    await userEvent.click(await screen.findByRole('button', { name: new RegExp(`^${column('bodyStyle')}`) }))
    const values = await screen.findByRole('group', { name: i18n.t('common.filterEditor.values') })
    await userEvent.click(within(values).getByRole('checkbox', { name: /Kombi/ }))

    await waitFor(() => {
      const calls = backend.callsTo(/^\/inventory\/stock-items$/, 'GET').filter((call) => call.params.get('limit') !== '1')
      expect(calls.at(-1)!.params.getAll('filter')).toEqual(['bodyStyle:equals:estate'])
    })
  })
})
