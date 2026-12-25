// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { detailsPresent } from '../../test/catalogueDetails'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { CODED_REFERENCE_ROUTES, configurationRead } from '../../test/configuratorFixtures'
import { specFieldLabelKey } from '../../configurationOptions'
import type { ConfigurationRead } from '../../../../api/types'
import { ConfiguratorOverlay } from './ConfiguratorOverlay'

// KAN-1604 (Anto, 2026-12-25, option A): the configurator's spec sheet says «Unbekannt (Code 11)» for a coded value
// the provider sent and Nexotec has not mapped, «Unbekannt» alone where the provider sent a word, and keeps the dash
// (or an empty list) for one it did not send. The summary step's card says the same.

const HINT = 'Vom Anbieter geliefert, wird von Nexotec zugeordnet'

function renderOverlay(over: Partial<ConfigurationRead> = {}) {
  const saved: Record<string, unknown>[] = []
  const stored = configurationRead({
    vehicleKind: 'passenger_car',
    unmappedCodes: [{ field: 'fuelType', code: '11' }, { field: 'vehicleClass', code: '4' }, { field: 'emissionStandard', code: null }],
    ...over,
  })
  installFakeBackend([
    {
      method: 'GET',
      match: /\/catalogue\/variants\/v1\/specification$/,
      handler: () => ({
        hasCatalogueMatch: true, hasProviderConnection: true, packagesAvailable: true, imagesAvailable: false, details: detailsPresent,
        dealerCanUploadImages: true, options: [], colours: [], tyreSpecs: [], images: [], optionRelations: [],
      }),
    },
    ...CODED_REFERENCE_ROUTES,
    {
      method: 'GET',
      match: /\/reference-data\/vehicle_class$/,
      handler: () => ({
        items: [{ id: 'rv-compact', listCode: 'vehicle_class', valueCode: 'compact', labelDe: 'Kompaktklasse', labelFr: 'Compacte', labelIt: 'Compatta', labelEn: 'Compact', sortOrder: 0, active: true, version: 1 }],
        nextCursor: null,
      }),
    },
    { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
    {
      method: 'PATCH',
      match: /\/configurations\/cfg-1$/,
      handler: (req) => {
        saved.push(req.body as Record<string, unknown>)
        return { ...stored, version: 2 }
      },
    },
  ])
  renderWithProviders(<ConfiguratorOverlay allowedModes={['build']} existing={stored} onCommitted={vi.fn()} onClose={vi.fn()} />)
  return saved
}

/** The field whose label starts with this text: the hint icon's name follows it. */
const field = (labelKey: string) => screen.findByRole('textbox', { name: new RegExp(`^${i18n.t(labelKey)}`) })
const iconIn = (input: HTMLElement) =>
  within(input.closest<HTMLElement>('.mantine-InputWrapper-root')!).queryByRole('img', { name: i18n.t('common.fieldHintIcon') })

describe('ConfiguratorOverlay — a code Nexotec has not mapped (KAN-1604)', () => {
  it('a locked coded field says it with its hint; one the provider did not send keeps its dash', async () => {
    renderOverlay()

    const fuel = await field('catalogueBrowse.columns.fuelType')
    expect(fuel).toHaveValue('Unbekannt (Code 11)')
    expect(fuel).toHaveAttribute('readonly')
    expect(fuel).toHaveAccessibleDescription(HINT)
    expect(iconIn(fuel)).toBeInTheDocument()

    const gearbox = await field('catalogueBrowse.columns.transmission')
    expect(gearbox).toHaveValue('—')
    expect(iconIn(gearbox)).not.toBeInTheDocument()
    const vehicleKind = await field('configurator.spec.fields.vehicleKind')
    await waitFor(() => expect(vehicleKind).toHaveValue('Personenwagen'))
    expect(iconIn(vehicleKind)).not.toBeInTheDocument()
  })

  it('a spec-sheet list says it in its empty field: the number, or «Unbekannt» alone for a word', async () => {
    renderOverlay()

    const vehicleClass = await field(specFieldLabelKey('vehicleClass'))
    expect(vehicleClass).toHaveValue('')
    expect(vehicleClass).toHaveAttribute('placeholder', 'Unbekannt (Code 4)')
    expect(vehicleClass).toHaveAccessibleDescription(HINT)
    expect(await field(specFieldLabelKey('emissionStandard'))).toHaveAttribute('placeholder', 'Unbekannt')
    const consumptionNorm = await field(specFieldLabelKey('consumptionNorm'))
    expect(consumptionNorm).not.toHaveAttribute('placeholder')
    expect(iconIn(consumptionNorm)).not.toBeInTheDocument()
  })

  it('says nothing beside a value, sends nothing of it, and shows the same on the summary step', async () => {
    const user = userEvent.setup()
    const saved = renderOverlay()

    const vehicleClass = await field(specFieldLabelKey('vehicleClass'))
    await user.click(vehicleClass)
    await user.click(await screen.findByRole('option', { name: 'Kompaktklasse' }))
    expect(vehicleClass).toHaveValue('Kompaktklasse')
    expect(iconIn(vehicleClass)).not.toBeInTheDocument()

    await user.click(screen.getByRole('tab', { name: new RegExp(`^${i18n.t('configurator.sections.summary')}`) }))
    const card = await screen.findByTestId('configuration-summary-card')
    expect(card).toHaveTextContent('Unbekannt (Code 11)')

    await user.click(screen.getByRole('button', { name: i18n.t('configurator.save') }))
    await waitFor(() => expect(saved.length).toBeGreaterThan(0))
    expect(JSON.stringify(saved)).not.toContain('unmappedCodes')
    expect(saved[0]).toMatchObject({ spec: { vehicleClass: 'compact' } })
  })
})
