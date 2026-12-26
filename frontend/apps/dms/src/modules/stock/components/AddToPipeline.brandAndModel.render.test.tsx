// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import { CODED_REFERENCE_ROUTES, configurationRead, pickCodedFields } from '../../vehicle/test/configuratorFixtures'
import { detailsPresent } from '../../vehicle/test/catalogueDetails'
import { StockListPage } from '../pages/StockListPage'
import { StockConfiguratorContent } from './stock-detail/StockConfiguratorContent'

// KAN-955 (Anto, 15.12.2026): a stock car needs at least brand and model. The take-in says so where
// the missing one is typed, in the configurator, and not one step later under the facts; the server
// refuses the same configuration. On a car in stock, a save that would empty them says why.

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

const CATALOGUE: FakeRoute[] = [
  { method: 'GET', match: /\/catalogue\/model-groups$/, handler: () => ({ items: [] }) },
  { method: 'GET', match: /\/catalogue\/facets$/, handler: () => ({ browseAvailable: true, coded: {}, numeric: {} }) },
  {
    method: 'GET',
    match: /\/catalogue\/variants$/,
    handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false, browseAvailable: true }),
  },
  ...CODED_REFERENCE_ROUTES,
  { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
  { method: 'GET', match: /^\/inventory\/stock-items$/, handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }) },
  { method: 'GET', match: /^\/dealerships\/[^/]+\/locations$/, handler: () => ({ items: [] }) },
]

const refusal = () => i18n.t('apiRefusal.reasons.configuration_needs_brand_and_model')

afterEach(() => cleanup())

describe('«Fahrzeug aufnehmen»: brand and model before the car is taken in (KAN-955)', () => {
  it.each([
    ['no model', { brandDisplayName: 'Audi', modelGroupName: null }],
    ['no brand', { brandDisplayName: '  ', modelGroupName: 'A4' }],
  ])('a configuration with %s stays in the configurator, which says why; completed, it goes on', async (_, names) => {
    const user = userEvent.setup()
    const saved = configurationRead({ source: 'manual', catalogueVariantId: null, variantName: null, ...names })
    const complete = { ...saved, brandDisplayName: 'Audi', modelGroupName: 'A4', version: 2 }
    const backend = installFakeBackend([
      { method: 'POST', match: /^\/configurations$/, handler: () => ({ __status: 201, body: saved }) },
      { method: 'PATCH', match: /^\/configurations\/[^/]+$/, handler: () => complete },
      { method: 'PATCH', match: /^\/configurations\/[^/]+\/options$/, handler: () => complete },
      ...CATALOGUE,
    ])
    renderWithProviders(<StockListPage />, { route: '/stock' })

    await user.click((await screen.findAllByRole('button', { name: i18n.t('stockList.newStockItem') }))[0])
    const overlay = await screen.findByRole('dialog')
    await user.click(within(overlay).getByRole('button', { name: i18n.t('configurator.find.manual') }))
    await pickCodedFields()
    await user.click(await within(overlay).findByRole('button', { name: i18n.t('stockIntake.next') }))

    expect(await within(overlay).findByText(refusal())).toBeInTheDocument()
    expect(within(overlay).queryByRole('heading', { name: i18n.t('stockIntake.facts.title') })).not.toBeInTheDocument()

    // The variant is optional: with brand and model «Weiter» leads to the facts, on the same configuration.
    await user.click(within(overlay).getByRole('button', { name: i18n.t('stockIntake.next') }))
    expect(await within(overlay).findByRole('heading', { name: i18n.t('stockIntake.facts.title') })).toBeInTheDocument()
    expect(backend.callsTo(/^\/configurations$/, 'POST')).toHaveLength(1)
  })
})

describe('«Konfiguration bearbeiten» on a stock car (KAN-955)', () => {
  it('a save refused over the emptied model says why, not only that it failed', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      {
        method: 'PATCH',
        match: /^\/configurations\/cfg-1$/,
        handler: () =>
          status(422, {
            error: {
              code: 'unprocessable_entity',
              message: 'A stock car needs at least brand and model.',
              details: { reason: 'configuration_needs_brand_and_model', fields: ['modelGroupName'] },
            },
          }),
      },
      {
        method: 'GET',
        match: /\/catalogue\/variants\/v1\/specification$/,
        handler: () => ({
          hasCatalogueMatch: true, hasProviderConnection: true, packagesAvailable: true, imagesAvailable: false, details: detailsPresent,
          dealerCanUploadImages: true, options: [], colours: [], tyreSpecs: [], images: [], optionRelations: [],
        }),
      },
      { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
    ])
    const onCommitted = vi.fn()
    renderWithProviders(
      <StockConfiguratorContent
        configuration={configurationRead()}
        item={undefined}
        canCorrectVin
        onCommitted={onCommitted}
        onClose={vi.fn()}
      />,
    )

    await user.click(await screen.findByRole('button', { name: i18n.t('configurator.save') }))

    expect(await screen.findByText(refusal())).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('configurator.saveError'))).not.toBeInTheDocument()
    expect(onCommitted).not.toHaveBeenCalled()
  })
})
