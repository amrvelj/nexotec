// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, status, type FakeRoute } from '../../../../test/fakeBackend'
import { detailsPresent } from '../../../vehicle/test/catalogueDetails'
import { CODED_REFERENCE_ROUTES, configurationRead } from '../../../vehicle/test/configuratorFixtures'
import { DetailsTab } from './DetailsTab'
import { HostConfigurationCard } from '../../../vehicle/components/configurator/HostConfigurationCard'
import { SpecificationTab } from '../../../vehicle/components/vehicle-detail/SpecificationTab'
import type { StockItemRead } from '../../../../api/types'

// KAN-459 — a salesperson on a stock vehicle could not answer «what is the
// towing capacity?»: the stock detail showed only a summary (PS, ccm, first
// registration, mileage, colour). PRD-Stock FR-I-07 block 2 is the full
// technical data, read-only, absent values «Nicht angegeben» in italic (KAN-923:
// one wording for an empty value everywhere). The
// same section, through the same card, shows on Vehicle 360 and the offer.

afterEach(async () => {
  await i18n.changeLanguage('de')
})

const NOW = '2026-10-01T09:00:00Z'
const ITEM: StockItemRead = {
  id: 's1', stockNumber: 'S-000002', vehicleLabel: 'VW Golf 8 GTI', vin: 'WVWZZZ1KZ00000001', vehicleId: null,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', ageingBucket: 'green',
  odometerKm: 12500, listPrice: '42500.00', effectivePrice: null, basePrice: null, bodyStyle: null,
  exteriorColour: null, firstRegistrationDate: '2021-04-01', inStockAt: NOW, leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, isInvoiceable: true,
  locationId: null, locationLabel: null, notionalInputTaxAmount: null, notionalInputTaxApplicable: null,
  notionalInputTaxOverridden: false, notionalInputTaxRate: null, orderDate: null, expectedDelivery: null,
  pipelineRef: null, purchaseDate: null, purchaseInvoiceRef: null, purchasePrice: null, supplierIsVatRegistered: null,
  supplierContactId: null, supplierLabel: null, valuationRefAmount: null, valuationRefId: null, valuationRefSource: null,
  valuationRefValuedAt: null, createdAt: NOW, updatedAt: NOW, version: 1,
  configurationId: 'cfg-1',
}

const CONFIGURATION = configurationRead({
  exteriorColour: 'Kings Red Metallic',
  // KAN-547 / KAN-479: the variant's rating for the car's year, with the year.
  energyRating: { category: 'b', year: 2021, source: 'bfe' },
  spec: {
    ps: 245,
    kw: 180,
    displacementCcm: 1984,
    towingCapacityKg: 1600,
    weightEmptyKg: null,
    consumptionMixed: '6.5',
    consumptionNorm: 'wltp',
    emissionStandard: 'euro_6d',
    co2Gkm: 148,
    modelYear: 2021,
    productionFrom: 201903,
    basePrice: '48900.00',
    basePriceYear: 2021,
  },
})

// The spec block's own reference lists (KAN-260: labels, never codes).
const SPEC_REFERENCE_ROUTES: FakeRoute[] = [
  {
    method: 'GET',
    match: /\/reference-data\/[a-z_]+$/,
    handler: (req) => {
      const listCode = req.pathname.split('/').pop()!
      const rows: Record<string, [string, string, string, string, string]> = {
        emission_standard: ['euro_6d', 'Euro 6d', 'Euro 6d', 'Euro 6d', 'Euro 6d'],
        consumption_norm: ['wltp', 'WLTP', 'WLTP', 'WLTP', 'WLTP'],
      }
      const row = rows[listCode]
      return {
        items: row
          ? [{ id: `rv-${row[0]}`, listCode, valueCode: row[0], labelDe: row[1], labelFr: row[2], labelIt: row[3], labelEn: row[4], sortOrder: 0, active: true, version: 1 }]
          : [],
        nextCursor: null,
      }
    },
  },
]

function backend() {
  return installFakeBackend([
    ...CODED_REFERENCE_ROUTES,
    ...SPEC_REFERENCE_ROUTES,
    { method: 'GET', match: /^\/configurations\/cfg-1$/, handler: () => CONFIGURATION },
    { method: 'GET', match: /^\/vehicle-mdm\/veh-1\/configuration$/, handler: () => CONFIGURATION },
  ])
}

/** The spec-grid cell whose label is exactly `label`. */
function cell(scope: HTMLElement, label: string): HTMLElement {
  return within(scope).getByText(label, { selector: 'div' }).parentElement as HTMLElement
}

describe('Stock detail — technical data (KAN-459, PRD-Stock FR-I-07 block 2)', () => {
  it('shows the towing capacity «1\'600 kg» beside its label, and every stored figure formatted', async () => {
    backend()
    renderWithProviders(
      <DetailsTab part="technical" item={ITEM} locale="de-CH" onSaveField={vi.fn()} onReload={vi.fn()} />,
    )

    const block = await screen.findByTestId('configuration-technical-data')
    expect(within(block).getByText(i18n.t('configurator.summary.technicalData'))).toBeInTheDocument()
    // The label drops its "(kg)": the value carries the unit.
    expect(cell(block, 'Anhängelast')).toHaveTextContent("Anhängelast1'600 kg")
    expect(cell(block, 'Hubraum')).toHaveTextContent("1'984 cm³")
    expect(cell(block, i18n.t('configurator.spec.fields.consumptionMixed'))).toHaveTextContent('6.5 l/100 km')
    expect(cell(block, 'CO₂')).toHaveTextContent('148 g/km')
    // A year is never grouped; a production month reads MM.YYYY.
    expect(cell(block, i18n.t('catalogueBrowse.columns.modelYear'))).toHaveTextContent(/2021$/)
    expect(cell(block, i18n.t('catalogueBrowse.columns.productionFrom'))).toHaveTextContent('03.2019')
    // Reference-coded values show their label, never the code.
    expect(await within(block).findByText('Euro 6d')).toBeInTheDocument()
    expect(within(block).getByText('WLTP')).toBeInTheDocument()
    expect(within(block).queryByText('euro_6d')).not.toBeInTheDocument()
    // Colours, as delivered.
    expect(cell(block, i18n.t('configurator.colour.exterior'))).toHaveTextContent('Kings Red Metallic')
    // KAN-547 / KAN-479 (ADR-042): the Energieetikette with the year it applied to, upper-cased.
    expect(cell(block, i18n.t('configurator.spec.fields.energyLabel'))).toHaveTextContent('B (2021)')
  })

  it('renders an absent value as italic «Nicht angegeben», never zero or blank', async () => {
    backend()
    renderWithProviders(
      <DetailsTab part="technical" item={ITEM} locale="de-CH" onSaveField={vi.fn()} onReload={vi.fn()} />,
    )

    const block = await screen.findByTestId('configuration-technical-data')
    const empty = within(cell(block, 'Leergewicht')).getByText('Nicht angegeben')
    expect(empty).toHaveStyle({ fontStyle: 'italic' })
    expect(within(cell(block, i18n.t('configurator.colour.interior'))).getByText('Nicht angegeben')).toBeInTheDocument()
  })

  it('keeps the commercial price group out of the technical block', async () => {
    backend()
    renderWithProviders(
      <DetailsTab part="technical" item={ITEM} locale="de-CH" onSaveField={vi.fn()} onReload={vi.fn()} />,
    )

    const block = await screen.findByTestId('configuration-technical-data')
    expect(within(block).queryByText(i18n.t('configurator.spec.groups.price'))).not.toBeInTheDocument()
    expect(within(block).queryByText(i18n.t('catalogueBrowse.columns.basePrice'))).not.toBeInTheDocument()
    expect(within(block).queryByText("CHF 48'900.00")).not.toBeInTheDocument()
  })

  // KAN-1265 PR 14 (Anto, 21.12.2026): block 2 is its own tab, «Technik & Ausstattung» — the
  // commercial card stays on «Übersicht», which draws no technical data.
  it('is on «Technik & Ausstattung», apart from «Fahrzeugdaten» on «Übersicht»', async () => {
    backend()
    const { unmount } = renderWithProviders(
      <DetailsTab part="technical" item={ITEM} locale="de-CH" onSaveField={vi.fn()} onReload={vi.fn()} />,
    )
    await screen.findByTestId('configuration-technical-data')
    expect(screen.queryByTestId('car-vehicle-data')).not.toBeInTheDocument()
    unmount()

    renderWithProviders(<DetailsTab part="overview" item={ITEM} locale="de-CH" onSaveField={vi.fn()} onReload={vi.fn()} />)
    // KAN-1265 PR 14b: «Übersicht»'s «Fahrzeugdaten» (the «Preise» card is gone, ruling ww).
    expect(await screen.findByTestId('car-vehicle-data')).toBeInTheDocument()
    expect(screen.queryByTestId('configuration-summary-card')).not.toBeInTheDocument()
  })

  it('follows the UI language', async () => {
    await i18n.changeLanguage('fr')
    backend()
    renderWithProviders(
      <DetailsTab part="technical" item={ITEM} locale="fr-CH" onSaveField={vi.fn()} onReload={vi.fn()} />,
    )

    const block = await screen.findByTestId('configuration-technical-data')
    expect(within(block).getByText('Données techniques')).toBeInTheDocument()
    expect(within(cell(block, 'Poids à vide')).getByText('Non renseigné')).toBeInTheDocument()
  })
})

describe('One technical section in every host (KAN-459 exit criterion 2)', () => {
  it('stock detail, Vehicle 360 and the offer card render the identical section', async () => {
    backend()
    renderWithProviders(
      <>
        <div data-testid="stock">
          <DetailsTab part="technical" item={ITEM} locale="de-CH" onSaveField={vi.fn()} onReload={vi.fn()} />
        </div>
        <div data-testid="vehicle-360">
          <SpecificationTab vehicleId="veh-1" />
        </div>
        <div data-testid="offer">
          <HostConfigurationCard configurationId="cfg-1" onOpenConfigurator={vi.fn()} />
        </div>
      </>,
    )

    const section = async (host: string) => {
      const scope = screen.getByTestId(host)
      const block = await within(scope).findByTestId('configuration-technical-data')
      await within(block).findByText('Euro 6d')
      return block
    }
    const stock = await section('stock')
    const v360 = await section('vehicle-360')
    const offer = await section('offer')
    // Same fields, same values, same order; only the column count differs.
    expect(v360.textContent).toBe(stock.textContent)
    expect(offer.textContent).toBe(stock.textContent)
  })
})

// KAN-556 (ADR-117 (2)) — a configured car is named by its configuration and
// follows it: «Bezeichnung» is shown, never edited here (the server refuses
// another name, `vehicle_label_follows_configuration`). A car without a
// configuration keeps its inline editor.
describe('Stock detail — a configured car\'s name follows its configuration (KAN-556)', () => {
  it('shows the name read-only, saying why, for a configured car', async () => {
    backend()
    const onSaveField = vi.fn()
    renderWithProviders(
      <DetailsTab part="overview" item={ITEM} locale="de-CH" onSaveField={onSaveField} onReload={vi.fn()} />,
    )

    const name = await screen.findByTestId('vehicle-label-read-only')
    expect(name).toHaveTextContent('VW Golf 8 GTI')
    // The reason is the kit's info icon beside it (KAN-443), named «Hinweis».
    expect(within(name.parentElement as HTMLElement).getByRole('img', { name: i18n.t('common.fieldHintIcon') })).toBeInTheDocument()
    name.click()
    expect(screen.queryByDisplayValue('VW Golf 8 GTI')).not.toBeInTheDocument()
    expect(onSaveField).not.toHaveBeenCalled()
  })

  it('keeps the inline editor for a car without a configuration', async () => {
    backend()
    renderWithProviders(
      <DetailsTab part="overview"
        item={{ ...ITEM, configurationId: null }}
        locale="de-CH"
        onSaveField={vi.fn()}
        onReload={vi.fn()}
      />,
    )

    const name = await screen.findByText('VW Golf 8 GTI')
    expect(screen.queryByTestId('vehicle-label-read-only')).not.toBeInTheDocument()
    name.click()
    expect(await screen.findByDisplayValue('VW Golf 8 GTI')).toBeInTheDocument()
  })
})

// KAN-211 (ADR-123) — «Neu laden», the one refresh of a car's licensed
// details, on the stock car's technical data, for dealer managers and
// platform staff: one request, the answer's per-detail states listed, the
// card re-read. Exit criterion 5 (KAN-212): the per-detail state on screen.
describe('Stock detail — «Neu laden» of the catalogue details (KAN-211)', () => {
  const reloaded = {
    hasCatalogueMatch: true, hasProviderConnection: true, packagesAvailable: true, imagesAvailable: true,
    dealerCanUploadImages: false, options: [], optionRelations: [], colours: [], tyreSpecs: [], images: [],
    details: { ...detailsPresent, images: { state: 'notInContract', loadedAt: '2026-11-08T10:00:00Z' } },
  }

  it('is offered to a dealer manager and asks the provider once, then lists each detail\'s state', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([
      ...CODED_REFERENCE_ROUTES,
      ...SPEC_REFERENCE_ROUTES,
      { method: 'GET', match: /^\/configurations\/cfg-1$/, handler: () => CONFIGURATION },
      { method: 'POST', match: /^\/catalogue\/variants\/v1\/details\/reload$/, handler: () => reloaded },
    ])
    renderWithProviders(
      <DetailsTab part="technical" item={ITEM} locale="de-CH" onSaveField={vi.fn()} onReload={vi.fn()} canReloadCatalogueDetails />,
    )

    await screen.findByTestId('configuration-technical-data')
    await user.click(screen.getByRole('button', { name: i18n.t('stockDetail.configuration.reloadDetails') }))

    const result = await screen.findByTestId('catalogue-details-reload-result')
    const calls = backend.callsTo(/\/details\/reload$/, 'POST')
    expect(calls).toHaveLength(1)
    expect(calls[0].headers.get('Idempotency-Key')).toBeTruthy()
    expect(within(result).getByTestId('reload-state-options')).toHaveTextContent(i18n.t('configurator.details.state.present'))
    expect(within(result).getByTestId('reload-state-images')).toHaveTextContent(i18n.t('configurator.details.state.notInContract'))
    // The card is re-read so its texts follow the fresh rows.
    await waitFor(() => expect(backend.callsTo(/^\/configurations\/cfg-1$/, 'GET').length).toBeGreaterThan(1))
  })

  it('is not offered to anyone else', async () => {
    backend()
    renderWithProviders(
      <DetailsTab part="technical" item={ITEM} locale="de-CH" onSaveField={vi.fn()} onReload={vi.fn()} />,
    )
    await screen.findByTestId('configuration-technical-data')
    expect(screen.queryByRole('button', { name: i18n.t('stockDetail.configuration.reloadDetails') })).not.toBeInTheDocument()
  })

  it('shows the refusal in the UI language when the API says no', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      ...CODED_REFERENCE_ROUTES,
      ...SPEC_REFERENCE_ROUTES,
      { method: 'GET', match: /^\/configurations\/cfg-1$/, handler: () => CONFIGURATION },
      { method: 'POST', match: /^\/catalogue\/variants\/v1\/details\/reload$/, handler: () => status(503, { error: { code: 'provider_unavailable', message: 'down' } }) },
    ])
    renderWithProviders(
      <DetailsTab part="technical" item={ITEM} locale="de-CH" onSaveField={vi.fn()} onReload={vi.fn()} canReloadCatalogueDetails />,
    )
    await screen.findByTestId('configuration-technical-data')
    await user.click(screen.getByRole('button', { name: i18n.t('stockDetail.configuration.reloadDetails') }))
    expect(await screen.findByRole('alert')).toHaveTextContent(i18n.t('stockDetail.configuration.reloadDetailsError'))
    expect(screen.queryByText('down')).not.toBeInTheDocument()
  })
})

// KAN-927 (FR-I-18; Anto, 2026-12-07, D4 = A): «Energieetikette abrufen» — the energy label alone,
// asked again; the line under the button says the current year's class from the answer, that no
// label is available for that year, or why nothing could be asked.
describe('Stock detail — «Energieetikette abrufen» (KAN-927)', () => {
  const renderWith = (answer: Record<string, unknown>) => {
    const backend = installFakeBackend([
      ...CODED_REFERENCE_ROUTES,
      ...SPEC_REFERENCE_ROUTES,
      { method: 'GET', match: /^\/configurations\/cfg-1$/, handler: () => CONFIGURATION },
      { method: 'POST', match: /^\/catalogue\/variants\/v1\/details\/energy-label\/reload$/, handler: () => answer },
    ])
    renderWithProviders(
      <DetailsTab part="technical" item={ITEM} locale="de-CH" onSaveField={vi.fn()} onReload={vi.fn()} canReloadCatalogueDetails />,
    )
    return backend
  }
  const present = { state: 'present', loadedAt: '2026-12-07T10:00:00Z' }

  it('asks the energy label alone and says the current year\'s class from the answer', async () => {
    const user = userEvent.setup()
    const backend = renderWith({ asked: true, state: present, year: 2026, category: 'c' })
    await screen.findByTestId('configuration-technical-data')
    await user.click(screen.getByRole('button', { name: i18n.t('stockDetail.configuration.energyLabelFetch') }))

    // The answer's year and class — not the car's first-registration year (2021, class B on the card).
    expect(await screen.findByTestId('energy-label-fetch-result')).toHaveTextContent(
      i18n.t('stockDetail.configuration.energyLabelFound', { category: 'C', year: 2026 }),
    )
    const calls = backend.callsTo(/\/details\/energy-label\/reload$/, 'POST')
    expect(calls).toHaveLength(1)
    expect(calls[0].headers.get('Idempotency-Key')).toBeTruthy()
    expect(backend.callsTo(/\/details\/reload$/, 'POST')).toHaveLength(0) // «Neu laden» is not asked
    // The card is re-read so its Energieetikette row follows the fresh rows.
    await waitFor(() => expect(backend.callsTo(/^\/configurations\/cfg-1$/, 'GET').length).toBeGreaterThan(1))
  })

  it('says «keine Energieetikette verfügbar» for the year when there is none', async () => {
    const user = userEvent.setup()
    renderWith({ asked: true, state: present, year: 2026, category: null })
    await screen.findByTestId('configuration-technical-data')
    await user.click(screen.getByRole('button', { name: i18n.t('stockDetail.configuration.energyLabelFetch') }))
    expect(await screen.findByTestId('energy-label-fetch-result')).toHaveTextContent(
      i18n.t('stockDetail.configuration.energyLabelNone', { year: 2026 }),
    )
  })

  it('says why nothing was asked for a car without a Typenschein', async () => {
    const user = userEvent.setup()
    renderWith({
      asked: false, notAskedReason: 'type_approval_required', year: 2026, category: 'b',
      state: { state: 'present', loadedAt: '2026-11-01T10:00:00Z' }, // a state stored earlier: the reason is the fetch's
    })
    await screen.findByTestId('configuration-technical-data')
    await user.click(screen.getByRole('button', { name: i18n.t('stockDetail.configuration.energyLabelFetch') }))
    // Never a class when nothing was asked, even with one held.
    expect(await screen.findByTestId('energy-label-fetch-result')).toHaveTextContent(
      i18n.t('configurator.details.typeApprovalRequired.title'),
    )
  })

  it('says this year\'s class even when an older year carries a note', async () => {
    const user = userEvent.setup()
    renderWith({ asked: true, state: { ...present, note: 'energy_label_ambiguous' }, year: 2026, category: 'c' })
    await screen.findByTestId('configuration-technical-data')
    await user.click(screen.getByRole('button', { name: i18n.t('stockDetail.configuration.energyLabelFetch') }))
    expect(await screen.findByTestId('energy-label-fetch-result')).toHaveTextContent(
      i18n.t('stockDetail.configuration.energyLabelFound', { category: 'C', year: 2026 }),
    )
  })

  it('says «nicht verfügbar» when the provider could not be reached', async () => {
    const user = userEvent.setup()
    renderWith({ asked: true, state: { state: 'unavailable', loadedAt: '2026-12-07T10:00:00Z' }, year: 2026, category: null })
    await screen.findByTestId('configuration-technical-data')
    await user.click(screen.getByRole('button', { name: i18n.t('stockDetail.configuration.energyLabelFetch') }))
    expect(await screen.findByTestId('energy-label-fetch-result')).toHaveTextContent(i18n.t('configurator.details.state.unavailable'))
  })

  it('is not offered to anyone else', async () => {
    backend()
    renderWithProviders(
      <DetailsTab part="technical" item={ITEM} locale="de-CH" onSaveField={vi.fn()} onReload={vi.fn()} />,
    )
    await screen.findByTestId('configuration-technical-data')
    expect(screen.queryByRole('button', { name: i18n.t('stockDetail.configuration.energyLabelFetch') })).not.toBeInTheDocument()
  })
})
