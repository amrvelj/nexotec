// @vitest-environment jsdom
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MantineProvider } from '@mantine/core'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AuthProvider } from '../../../../auth/AuthContext'
import { testTheme } from '../../../../test/testTheme'
import i18n from '../../../../i18n'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { TranslatedOverlayProvider } from '../../../../test/TranslatedOverlayProvider'
import { MemoryRouter } from 'react-router-dom'
import { DetailsTab } from './DetailsTab'
import type { StockItemRead } from '../../../../api/types'

// KAN-872: the tab asks the session whether the trade-in's valuation may be read.
beforeEach(() => {
  installFakeBackend([])
})

// KAN-160: the commercial card's inline-edit fields show the Swiss-formatted
// value (`12'500`, `CHF 42'500.00`) — the same figure the spec grid above
// shows — while the editor still opens on the raw value the API accepts.
// KAN-463: a car without a configuration offers «Konfiguration zuordnen»,
// which reads the query client and opens an overlay, so each render carries both.

afterEach(async () => {
  await i18n.changeLanguage('de')
})

const NOW = '2026-10-01T09:00:00Z'
const ITEM: StockItemRead = {
  id: 's1', stockNumber: 'ST-1001', vehicleLabel: 'VW Golf GTI', vin: 'WVWZZZ1KZ00000001', vehicleId: null,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', ageingBucket: 'green',
  odometerKm: 12500, listPrice: '42500.00', effectivePrice: '41900.50', basePrice: null, bodyStyle: null,
  exteriorColour: null, firstRegistrationDate: '2021-04-01', inStockAt: NOW, leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, isInvoiceable: true,
  locationId: null, locationLabel: null, notionalInputTaxAmount: null, notionalInputTaxApplicable: null,
  notionalInputTaxOverridden: false, notionalInputTaxRate: null, orderDate: null, expectedDelivery: null,
  pipelineRef: null, purchaseDate: null, purchaseInvoiceRef: null, purchasePrice: null, supplierIsVatRegistered: null,
  supplierContactId: null, supplierLabel: null, valuationRefAmount: null, valuationRefId: null, valuationRefSource: null,
  valuationRefValuedAt: null, createdAt: NOW, updatedAt: NOW, version: 1,
}

describe('DetailsTab commercial card', () => {
  it('shows the Swiss-formatted odometer and prices under the French UI, and edits the raw value', async () => {
    await i18n.changeLanguage('fr')
    const user = userEvent.setup()
    render(
      <MantineProvider theme={testTheme} env="test">
        <QueryClientProvider client={new QueryClient()}>
          <AuthProvider>
            <TranslatedOverlayProvider>
              <DetailsTab part="overview" item={ITEM} locale="fr-CH" onSaveField={vi.fn()} onReload={vi.fn()} />
            </TranslatedOverlayProvider>
          </AuthProvider>
        </QueryClientProvider>
      </MantineProvider>,
    )

    // KAN-924: the mileage carries the unit; KAN-949: it is said once, in the hero, edited there.
    const mileages = screen.getAllByText("12'500 km")
    expect(mileages).toHaveLength(1)
    expect(screen.getAllByText("CHF 42'500.00").length).toBeGreaterThan(0)
    // KAN-1265 PR 14b (ruling ww): the Effektivpreis is the hero's, said once — not on «Übersicht».
    expect(screen.queryByText("CHF 41'900.50")).toBeNull()

    await user.click(mileages[0])
    expect(screen.getByDisplayValue('12500')).toBeInTheDocument()
  })
})

// KAN-333 — the first registration and purchase dates are date-only values;
// formatDate rendered them a day early anywhere west of Greenwich.
describe('DetailsTab — date-only fields keep their day west of Greenwich (KAN-333)', () => {
  let tz: string | undefined
  beforeAll(() => {
    tz = process.env.TZ
    process.env.TZ = 'Pacific/Honolulu'
  })
  afterAll(() => {
    if (tz === undefined) delete process.env.TZ
    else process.env.TZ = tz
  })

  it('renders the first registration and purchase dates as the recorded day', async () => {
    render(
      <MantineProvider theme={testTheme} env="test">
        <QueryClientProvider client={new QueryClient()}>
          <AuthProvider>
            <TranslatedOverlayProvider>
              <DetailsTab part="overview"
                item={{ ...ITEM, firstRegistrationDate: '2021-04-01', purchaseDate: '2026-09-15', purchasePrice: '20000.00' }}
                locale="de-CH"
                onSaveField={vi.fn()}
                onReload={vi.fn()}
              />
            </TranslatedOverlayProvider>
          </AuthProvider>
        </QueryClientProvider>
      </MantineProvider>,
    )

    expect(screen.getByText('01.04.2021')).toBeInTheDocument()
    // The purchase card sits behind the commercial-data disclosure.
    await screen.findByTestId('car-purchase-card') // PR 14b: the card is open, no fold
    expect(screen.getByText('15.09.2026')).toBeInTheDocument()
    expect(screen.queryByText('31.03.2021')).not.toBeInTheDocument()
    expect(screen.queryByText('14.09.2026')).not.toBeInTheDocument()
  })
})

// KAN-359 (Anto, option A) — a car with a list price but no selling price
// yet showed a 28-px "not set" headline. KAN-1265 PR 14b (ruling ww): the headline
// is gone, the hero says the selling price; the list price is «Fahrzeugdaten»'s row.
describe('DetailsTab — the list price before a selling price is built (KAN-359, KAN-1265 PR 14b)', () => {
  function renderItem(item: StockItemRead) {
    return render(
      <MantineProvider theme={testTheme} env="test">
        <QueryClientProvider client={new QueryClient()}>
          <AuthProvider>
            <TranslatedOverlayProvider>
              <DetailsTab part="overview" item={item} locale="fr-CH" onSaveField={vi.fn()} onReload={vi.fn()} />
            </TranslatedOverlayProvider>
          </AuthProvider>
        </QueryClientProvider>
      </MantineProvider>,
    )
  }

  it('shows the list price in its row, never "not set", in fr', async () => {
    await i18n.changeLanguage('fr')
    renderItem({ ...ITEM, listPrice: '24900.00', effectivePrice: null })

    const row = screen.getByTestId('vehicle-data-listPrice')
    expect(row).toHaveTextContent('Prix catalogue')
    expect(row).toHaveTextContent("CHF 24'900.00")
    expect(row).not.toHaveTextContent(i18n.t('common.notSet'))
    expect(screen.queryByText('Prix de vente pas encore établi')).toBeNull()
  })
})

// KAN-535: a pre-1981 car bought under its chassis number shows that number
// as «Chassisnummer», never as a VIN; a VIN car keeps «VIN».
describe('DetailsTab — the identifier is named for what it is (KAN-535)', () => {
  const renderWith = (vin: string) =>
    render(
      <MantineProvider theme={testTheme} env="test">
        <QueryClientProvider client={new QueryClient()}>
          <AuthProvider>
            <TranslatedOverlayProvider>
              <DetailsTab part="overview" item={{ ...ITEM, vin }} locale="de-CH" onSaveField={vi.fn()} onReload={vi.fn()} />
            </TranslatedOverlayProvider>
          </AuthProvider>
        </QueryClientProvider>
      </MantineProvider>,
    )

  it('labels a chassis number «Chassisnummer»', () => {
    renderWith('1794640162516')
    expect(screen.getByText('Chassisnummer')).toBeInTheDocument()
    expect(screen.queryByText('VIN')).not.toBeInTheDocument()
  })

  it('labels a VIN «VIN»', () => {
    renderWith('WVWZZZ1KZ00000001')
    expect(screen.getByText('VIN')).toBeInTheDocument()
    expect(screen.queryByText('Chassisnummer')).not.toBeInTheDocument()
  })
})

// KAN-465: the purchase card names the supplier contact and links to it; a
// booking from before KAN-465 keeps the name typed then, unlinked.
describe('DetailsTab — the supplier on the purchase card (KAN-465)', () => {
  const renderBooked = (item: Partial<StockItemRead>) =>
    render(
      <MantineProvider theme={testTheme} env="test">
        <QueryClientProvider client={new QueryClient()}>
          <MemoryRouter>
            <AuthProvider>
              <TranslatedOverlayProvider>
                <DetailsTab part="overview"
                  item={{ ...ITEM, purchaseDate: '2026-11-20', purchasePrice: '21500.00', ...item }}
                  locale="de-CH"
                  onSaveField={vi.fn()}
                  onReload={vi.fn()}
                />
              </TranslatedOverlayProvider>
            </AuthProvider>
          </MemoryRouter>
        </QueryClientProvider>
      </MantineProvider>,
    )

  it('links the supplier contact', async () => {
    renderBooked({ supplierContactId: 'c-amag', supplierLabel: 'AMAG Import AG' })
    await screen.findByTestId('car-purchase-card') // PR 14b: the card is open, no fold

    expect(screen.getByRole('link', { name: 'AMAG Import AG' })).toHaveAttribute('href', '/contacts/c-amag')
  })

  it('shows a typed name from before as text', async () => {
    renderBooked({ supplierContactId: null, supplierLabel: 'Privat, Hans Muster' })
    await screen.findByTestId('car-purchase-card') // PR 14b: the card is open, no fold

    expect(screen.getByText('Privat, Hans Muster')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Privat, Hans Muster' })).toBeNull()
  })
})
