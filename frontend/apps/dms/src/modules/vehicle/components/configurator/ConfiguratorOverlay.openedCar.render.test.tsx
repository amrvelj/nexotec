// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import type { CatalogueVariantRead } from '../../../../api/types'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, unansweredFakeRequests } from '../../../../test/fakeBackend'
import { GOLF_CANDIDATE, catalogueVariant, configurationRead, identification } from '../../test/configuratorFixtures'
import { detailsPresent } from '../../test/catalogueDetails'
import { specFieldLabelKey } from '../../configurationOptions'
import { ConfiguratorOverlay } from './ConfiguratorOverlay'

// KAN-1316 (ADR-NEW-1316) — opening a car is what stores the provider's full data for it, and the save copies
// what is stored. So the configurator shows those values once the opening has answered, before the save; it asks
// the provider nothing more for it: the opening stays one request, and what it stored is read from Nexotec
// (`test_kan1316_…` in `tests/vehicle/test_catalogue_details_on_open.py`).

// What a browse or a search stored: no price, no model type, no class.
const SEARCHED = { ps: 245, trimName: null, modelTypeName: null, basePrice: null, towingCapacityKg: null }
// What the opening made of it.
const OPENED = { ps: 245, trimName: 'GTI', modelTypeName: 'Golf GTI 2.0 TSI', basePrice: '42500.00', towingCapacityKg: 1600 }

function install(answered: Partial<CatalogueVariantRead> = {}) {
  let opened = false
  let answer: () => void = () => {}
  const held = new Promise<void>((resolve) => {
    answer = () => {
      opened = true
      resolve()
    }
  })
  const backend = installFakeBackend([
    {
      method: 'GET',
      match: /^\/vehicle-identification$/,
      handler: () => identification({ outcome: 'variants', variants: [GOLF_CANDIDATE] }),
    },
    {
      method: 'GET',
      match: /^\/catalogue\/variants\/v1$/,
      handler: () =>
        opened
          ? catalogueVariant({ spec: OPENED, ...answered })
          : catalogueVariant({ spec: SEARCHED, bodyStyle: null }),
    },
    {
      method: 'GET',
      match: /\/catalogue\/variants\/v1\/specification$/,
      handler: async () => {
        await held
        return {
          hasCatalogueMatch: true, hasProviderConnection: true, packagesAvailable: true, imagesAvailable: false, details: detailsPresent,
          dealerCanUploadImages: true, options: [], colours: [], tyreSpecs: [], images: [], optionRelations: [],
        }
      },
    },
    { method: 'POST', match: /^\/configurations$/, handler: () => ({ __status: 201, body: configurationRead() }) },
    { method: 'GET', match: /\/catalogue\/model-groups$/, handler: () => ({ items: [] }) },
    { method: 'GET', match: /\/catalogue\/facets$/, handler: () => ({ browseAvailable: true, coded: {}, numeric: {} }) },
    {
      method: 'GET',
      match: /\/catalogue\/variants$/,
      handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false, browseAvailable: true }),
    },
    { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
  ])
  return { backend, answer: () => answer() }
}

const label = (key: string) => i18n.t(specFieldLabelKey(key))
const field = (key: string) => screen.getByLabelText(label(key))
const loadingNote = () => screen.queryByText(i18n.t('configurator.spec.loadingCatalogue'))

async function openCar() {
  const user = userEvent.setup()
  const onClose = vi.fn()
  const onCommitted = vi.fn()
  // The host prefilled the identification, so nothing counts as typed yet (KAN-1286).
  renderWithProviders(
    <ConfiguratorOverlay allowedModes={['build']} initialVin="2CD456" onCommitted={onCommitted} onClose={onClose} />,
  )
  await user.click(await screen.findByRole('button', { name: i18n.t('configurator.identify.submit') }))
  await user.click(await screen.findByText('Volkswagen Golf GTI'))
  await screen.findByLabelText(label('modelTypeName'))
  return { user, onClose, onCommitted }
}

describe('ConfiguratorOverlay — the provider’s data of a car just opened (KAN-1316)', () => {
  it('shows what the opening stored before the car is saved, and says so while it is loading', async () => {
    const { backend, answer } = install()
    await openCar()
    expect(field('modelTypeName')).toHaveValue('')
    expect(loadingNote()).toBeInTheDocument()

    answer()

    await waitFor(() => expect(field('modelTypeName')).toHaveValue('Golf GTI 2.0 TSI'))
    expect(field('trimName')).toHaveValue('GTI')
    expect(field('basePrice')).toHaveDisplayValue(/42\D?500/)
    expect(field('towingCapacityKg')).toHaveValue('1600')
    // a coded field the opening brought: read-only, no longer «—»
    expect(screen.getByRole('textbox', { name: i18n.t('catalogueBrowse.columns.bodyStyle') })).not.toHaveValue('—')
    expect(loadingNote()).not.toBeInTheDocument()

    // The provider is asked by the opening alone, once, as before; the stored variant is read again.
    expect(backend.callsTo(/\/specification$/)).toHaveLength(1)
    expect(backend.callsTo(/\/details\//)).toHaveLength(0)
    expect(backend.callsTo(/^\/catalogue\/variants\/v1$/)).toHaveLength(2)
    expect(backend.callsTo(/^\/configurations/)).toHaveLength(0)
  })

  it('keeps what the advisor typed or cleared while it was loading, and sends only that as theirs', async () => {
    const { backend, answer } = install({ spec: { ...OPENED, ps: 300 } })
    const { user, onCommitted } = await openCar()
    await user.type(field('modelTypeName'), 'Einzelstück')
    await user.clear(field('ps'))

    answer()

    await waitFor(() => expect(field('trimName')).toHaveValue('GTI'))
    const changed = i18n.t('configurator.spec.overridden')
    expect(screen.getByLabelText(`${label('modelTypeName')} • ${changed}`)).toHaveValue('Einzelstück')
    expect(screen.getByLabelText(`${label('ps')} • ${changed}`)).toHaveValue('')

    await user.click(screen.getByRole('button', { name: i18n.t('configurator.saveNew') }))
    await waitFor(() => expect(onCommitted).toHaveBeenCalledTimes(1))
    expect((backend.callsTo(/^\/configurations$/, 'POST')[0].body as { spec: unknown }).spec).toEqual({
      modelTypeName: 'Einzelstück',
      ps: null,
    })
  })

  it('the values that arrived are not the advisor’s: leaving asks nothing', async () => {
    const { answer } = install()
    const { user, onClose } = await openCar()
    answer()
    await waitFor(() => expect(field('trimName')).toHaveValue('GTI'))
    await user.click(screen.getByRole('button', { name: i18n.t('common.cancel') }))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('and what was typed before they arrived is still asked about', async () => {
    const { answer } = install()
    const { user, onClose } = await openCar()
    await user.type(field('modelTypeName'), 'Einzelstück')
    answer()
    await waitFor(() => expect(field('trimName')).toHaveValue('GTI'))
    await user.click(screen.getByRole('button', { name: i18n.t('common.cancel') }))
    expect(await screen.findByRole('dialog', { name: i18n.t('common.discardQuestion.title') })).toBeInTheDocument()
    expect(onClose).not.toHaveBeenCalled()
  })

  it('a saved configuration keeps its values: the catalogue comes back only through «Katalogdaten abgleichen»', async () => {
    const { backend, answer } = install()
    answer()
    renderWithProviders(
      <ConfiguratorOverlay
        allowedModes={['build']}
        existing={configurationRead({ spec: SEARCHED })}
        onCommitted={vi.fn()}
        onClose={vi.fn()}
      />,
    )
    // The options tab shows its loaded state once the opening has answered.
    await userEvent.setup().click(await screen.findByRole('tab', { name: i18n.t('configurator.sections.options') }))
    await waitFor(() => expect(backend.callsTo(/\/specification$/)).toHaveLength(1))
    await waitFor(() => expect(unansweredFakeRequests()).toEqual([]))
    await userEvent.setup().click(screen.getByRole('tab', { name: i18n.t('configurator.sections.specification') }))
    expect(field('modelTypeName')).toHaveValue('')
    expect(loadingNote()).not.toBeInTheDocument()
    expect(backend.callsTo(/^\/catalogue\/variants\/v1$/)).toHaveLength(0)
  })
})
