// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import type { ConfigurationRead } from '../../../../api/types'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, type FakeRoute } from '../../../../test/fakeBackend'
import { GOLF_CANDIDATE, catalogueVariant, configurationRead, identification } from '../../test/configuratorFixtures'
import { detailsPresent } from '../../test/catalogueDetails'
import { specFieldLabelKey } from '../../configurationOptions'
import { ConfiguratorOverlay } from './ConfiguratorOverlay'

// KAN-1612 (FR-C-03, ADR-NEW-1612) — what the advisor typed over the catalogue's value survives the first
// save, the reopening and the next save. The backend below keeps what it is sent, as the real one does:
// `tests/vehicle/test_kan1612_advisor_values_survive.py` holds it to the same names.

type Spec = Record<string, unknown>

function install() {
  let stored: ConfigurationRead = configurationRead({ spec: catalogueVariant().spec })
  const keep = (body: { spec: Spec; notes: string | null }) => {
    stored = {
      ...stored,
      spec: { ...stored.spec, ...body.spec },
      overriddenFields: [...new Set([...stored.overriddenFields, ...Object.keys(body.spec)])],
      notes: body.notes,
      version: stored.version + 1,
    }
    return stored
  }
  const routes: FakeRoute[] = [
    {
      method: 'GET',
      match: /^\/vehicle-identification$/,
      handler: () => identification({ outcome: 'variants', variants: [GOLF_CANDIDATE] }),
    },
    { method: 'GET', match: /^\/catalogue\/variants\/v1$/, handler: () => catalogueVariant({ spec: { ps: 245, weightEmptyKg: 1463 } }) },
    {
      method: 'GET',
      match: /\/catalogue\/variants\/v1\/specification$/,
      handler: () => ({
        hasCatalogueMatch: true, hasProviderConnection: true, packagesAvailable: true, imagesAvailable: false, details: detailsPresent,
        dealerCanUploadImages: true, options: [], colours: [], tyreSpecs: [], images: [], optionRelations: [],
      }),
    },
    { method: 'POST', match: /^\/configurations$/, handler: (req) => ({ __status: 201, body: keep(req.body as never) }) },
    { method: 'PATCH', match: /^\/configurations\/cfg-1$/, handler: (req) => keep(req.body as never) },
    { method: 'PATCH', match: /^\/configurations\/cfg-1\/options$/, handler: () => stored },
    { method: 'GET', match: /\/catalogue\/model-groups$/, handler: () => ({ items: [] }) },
    { method: 'GET', match: /\/catalogue\/facets$/, handler: () => ({ browseAvailable: true, coded: {}, numeric: {} }) },
    {
      method: 'GET',
      match: /\/catalogue\/variants$/,
      handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false, browseAvailable: true }),
    },
    { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
  ]
  const backend = installFakeBackend(routes)
  return {
    stored: () => stored,
    sentSpec: (method: 'POST' | 'PATCH') =>
      (backend.callsTo(/^\/configurations(\/cfg-1)?$/, method).at(-1)?.body as { spec: Spec } | undefined)?.spec,
  }
}

const label = (key: string) => i18n.t(specFieldLabelKey(key))
const markedLabel = (key: string) => `${label(key)} • ${i18n.t('configurator.spec.overridden')}`

/** Reopens a stored configuration, changes its notes and saves. */
async function reopenAndSave(user: ReturnType<typeof userEvent.setup>, existing: ConfigurationRead) {
  cleanup()
  const onCommitted = vi.fn()
  renderWithProviders(<ConfiguratorOverlay allowedModes={['build']} existing={existing} onCommitted={onCommitted} onClose={vi.fn()} />)
  await screen.findByText(i18n.t('configurator.spec.groups.powertrain'))
  return {
    save: async () => {
      await user.click(screen.getByRole('tab', { name: i18n.t('configurator.sections.summary') }))
      fireEvent.change(await screen.findByLabelText(i18n.t('configurator.summary.notesLabel')), { target: { value: 'neu' } })
      await user.click(screen.getByRole('button', { name: i18n.t('configurator.save') }))
      await waitFor(() => expect(onCommitted).toHaveBeenCalledTimes(1))
    },
  }
}

describe('ConfiguratorOverlay — the advisor’s own values (KAN-1612)', () => {
  it('a value typed over the catalogue’s survives the first save, the reopening and the next save, marked as changed', async () => {
    const user = userEvent.setup()
    const backend = install()
    const onCommitted = vi.fn()
    renderWithProviders(
      <ConfiguratorOverlay allowedModes={['build']} initialVin="2CD456" onCommitted={onCommitted} onClose={vi.fn()} />,
    )
    await user.click(await screen.findByRole('button', { name: i18n.t('configurator.identify.submit') }))
    await user.click(await screen.findByText('Volkswagen Golf GTI'))
    // One change event, not keystrokes: each redraws the whole form, and what is typed is not the subject here.
    fireEvent.change(await screen.findByLabelText(label('weightEmptyKg')), { target: { value: '1500' } })
    await user.click(screen.getByRole('button', { name: i18n.t('configurator.saveNew') }))
    await waitFor(() => expect(onCommitted).toHaveBeenCalledTimes(1))
    expect(backend.sentSpec('POST')).toEqual({ weightEmptyKg: 1500 })

    const reopened = await reopenAndSave(user, onCommitted.mock.calls[0][0] as ConfigurationRead)
    expect(screen.getByLabelText(markedLabel('weightEmptyKg'))).toHaveValue('1500')
    await reopened.save()

    expect(backend.sentSpec('PATCH')).toEqual({ weightEmptyKg: 1500 })
    expect(backend.stored().spec.weightEmptyKg).toBe(1500)
  })

  it('a field cleared on purpose is still cleared after reopening and saving', async () => {
    const user = userEvent.setup()
    const backend = install()
    const { save } = await reopenAndSave(
      user,
      configurationRead({ spec: { ps: 245, weightEmptyKg: null }, overriddenFields: ['weightEmptyKg'] }),
    )
    expect(screen.getByLabelText(markedLabel('weightEmptyKg'))).toHaveValue('')
    await save()

    expect(backend.sentSpec('PATCH')).toEqual({ weightEmptyKg: null })
  })

  it('a changed field this screen has no field for is left alone, never sent as cleared', async () => {
    const user = userEvent.setup()
    const backend = install()
    // `weight_empty_kg`: the spelling the server used to answer; `fuelType`: a coded field, the catalogue's.
    const { save } = await reopenAndSave(
      user,
      configurationRead({ spec: { ps: 210, weightEmptyKg: 1500 }, overriddenFields: ['ps', 'weight_empty_kg', 'fuelType'] }),
    )
    await save()

    expect(backend.sentSpec('PATCH')).toEqual({ ps: 210 })
  })
})
