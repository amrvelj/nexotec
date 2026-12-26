// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { detailsPresent } from '../../test/catalogueDetails'
import { installFakeBackend, status } from '../../../../test/fakeBackend'
import { configurationRead } from '../../test/configuratorFixtures'
import { ConfiguratorOverlay } from './ConfiguratorOverlay'

// KAN-950 (Anto, 2026-12-03): a `record` configuration's mileage — the trade-in's in Sales, a
// valuation's, a workshop car's before its VIN — is typed into the shared mileage field: a «-»
// is refused in place and nothing is saved; below the mileage the configuration was saved with
// it names that reading and is saved only once confirmed.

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

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)

const CAR_VIN = 'WVWZZZ1KZAW950001'

function install() {
  const saved: Record<string, unknown>[] = []
  const posted: Record<string, unknown>[] = []
  const backend = installFakeBackend([
    // KAN-1090: the record a configuration carrying this VIN is linked to on its save.
    {
      method: 'GET',
      match: /^\/configurations\/vehicle-link$/,
      handler: (req) =>
        req.params.get('vin') === CAR_VIN
          ? { vehicleId: 'veh-1', vehicleNumber: 'F-000001' }
          : status(404, { error: { code: 'not_found', message: 'x', details: {} } }),
    },
    {
      method: 'POST',
      match: /^\/configurations$/,
      handler: (req) => {
        posted.push(req.body as Record<string, unknown>)
        return { __status: 201, body: configurationRead({ mode: 'record', vehicleId: 'veh-1', vehicleLabel: 'F-000001', vin: CAR_VIN }) }
      },
    },
    {
      method: 'GET',
      match: /^\/vehicle-mdm\/veh-1\/odometer-readings$/,
      handler: () => [{ id: 'r1', value: 41000, readingDate: '2026-11-02', source: 'service_visit', implausible: false }],
    },
    { method: 'GET', match: /^\/vehicle-mdm\/veh-1$/, handler: () => ({ id: 'veh-1', vehicleNumber: 'F-000001', vin: 'WVWZZZ1KZAW950001' }) },
    {
      method: 'GET',
      match: /\/catalogue\/variants\/v1\/specification$/,
      handler: () => ({
        hasCatalogueMatch: true, hasProviderConnection: true, packagesAvailable: true, imagesAvailable: false, details: detailsPresent,
        dealerCanUploadImages: true, options: [], colours: [], tyreSpecs: [], images: [], optionRelations: [],
      }),
    },
    { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
    {
      method: 'PATCH',
      match: /\/configurations\/cfg-1$/,
      handler: (req) => {
        saved.push(req.body as Record<string, unknown>)
        return configurationRead({ mode: 'record', mileageKm: (req.body as { mileageKm: number }).mileageKm, version: 2 })
      },
    },
    { method: 'PATCH', match: /\/configurations\/cfg-1\/options$/, handler: () => configurationRead({ mode: 'record', version: 3 }) },
  ])
  return { saved: () => saved, posted: () => posted, backend }
}

function renderOverlay(onCommitted = vi.fn(), linked = false, knownVehicleId: string | null = null) {
  renderWithProviders(
    <ConfiguratorOverlay
      allowedModes={['record']}
      existing={configurationRead({ mode: 'record', mileageKm: 30000, ...(linked ? { vehicleId: 'veh-1', vehicleLabel: 'F-000001' } : {}) })}
      knownVehicleId={knownVehicleId}
      onCommitted={onCommitted}
      onClose={vi.fn()}
    />,
  )
}

describe('ConfiguratorOverlay — the record mode mileage is the shared mileage field (KAN-950)', () => {
  it('refuses a minus sign in place and saves nothing', async () => {
    const user = userEvent.setup()
    const ctx = install()
    renderOverlay()
    const field = await screen.findByRole('textbox', { name: t('configurator.summary.mileage') })
    await user.clear(field)
    await user.type(field, '-5')
    await user.click(screen.getByRole('button', { name: t('configurator.save') }))
    expect(field).toHaveValue('-5')
    expect(screen.getByText(t('common.mileage.invalid'))).toBeInTheDocument()
    expect(ctx.saved()).toHaveLength(0)
  })

  it('below the saved mileage it names that reading and saves once confirmed', async () => {
    const user = userEvent.setup()
    const ctx = install()
    const onCommitted = vi.fn()
    renderOverlay(onCommitted)
    const field = await screen.findByRole('textbox', { name: t('configurator.summary.mileage') })
    await user.clear(field)
    await user.type(field, '25000')
    expect(screen.getByTestId('mileage-below-last')).toHaveTextContent(t('common.mileage.belowLast', { last: "30'000 km" }))
    await user.click(screen.getByRole('button', { name: t('configurator.save') }))
    expect(await screen.findByText(t('common.mileage.confirmMissing'))).toBeInTheDocument()
    expect(ctx.saved()).toHaveLength(0)

    await user.click(screen.getByRole('checkbox', { name: t('common.mileage.confirmLower', { km: "25'000 km" }) }))
    await user.click(screen.getByRole('button', { name: t('configurator.save') }))
    await waitFor(() => expect(ctx.saved()).toHaveLength(1))
    expect(ctx.saved()[0]).toMatchObject({ mileageKm: 25000 })
  })

  it("a configuration linked to a vehicle record checks against the car's readings (review finding)", async () => {
    const user = userEvent.setup()
    const ctx = install()
    renderOverlay(vi.fn(), true)
    const field = await screen.findByRole('textbox', { name: t('configurator.summary.mileage') })
    await user.clear(field)
    await user.type(field, '35000') // above the configuration's 30'000, below the car's 41'000
    await waitFor(() =>
      expect(screen.getByTestId('mileage-below-last')).toHaveTextContent(t('common.mileage.belowLast', { last: "41'000 km" })),
    )
    await user.click(screen.getByRole('button', { name: t('configurator.save') }))
    expect(await screen.findByText(t('common.mileage.confirmMissing'))).toBeInTheDocument()
    expect(ctx.saved()).toHaveLength(0)
  })

  it('opened by a host that knows the car (a valuation from the Vehicle 360), its record readings count before any link (re-review finding)', async () => {
    const user = userEvent.setup()
    install()
    renderOverlay(vi.fn(), false, 'veh-1')
    const field = await screen.findByRole('textbox', { name: t('configurator.summary.mileage') })
    await user.clear(field)
    await user.type(field, '35000')
    await waitFor(() =>
      expect(screen.getByTestId('mileage-below-last')).toHaveTextContent(t('common.mileage.belowLast', { last: "41'000 km" })),
    )
  })

  // KAN-1090: a new configuration whose VIN names an existing record is checked against that
  // car's readings before the save links it — the record asked by the read that names no plate
  // (never the Vehicles search or the shared lookup).
  it('a new configuration whose VIN names an existing car checks against its readings before the save (KAN-1090)', async () => {
    const user = userEvent.setup()
    const ctx = install()
    renderWithProviders(
      <ConfiguratorOverlay allowedModes={['record']} initialVin={CAR_VIN} onCommitted={vi.fn()} onClose={vi.fn()} />,
    )
    await user.click(await screen.findByRole('button', { name: t('configurator.find.manual') }))
    const field = await screen.findByRole('textbox', { name: t('configurator.summary.mileage') })
    await user.type(field, '35000') // below the car's 41'000

    await waitFor(() =>
      expect(screen.getByTestId('mileage-below-last')).toHaveTextContent(t('common.mileage.belowLast', { last: "41'000 km" })),
    )
    // KAN-1208: a held mileage is named in the process bar; the save is pale until it is confirmed.
    expect(screen.getByRole('button', { name: t('configurator.saveNew') })).toHaveAttribute('data-ready', 'false')
    expect(document.querySelector('[data-process-bar]')).toHaveTextContent(t('configurator.summary.mileage'))
    await user.click(screen.getByRole('button', { name: t('configurator.saveNew') }))
    expect(await screen.findByText(t('common.mileage.confirmMissing'))).toBeInTheDocument()
    expect(ctx.posted()).toHaveLength(0)
    const [asked] = ctx.backend.callsTo(/^\/configurations\/vehicle-link$/, 'GET')
    expect(asked.params.get('vin')).toBe(CAR_VIN)
    expect(ctx.backend.callsTo(/^\/vehicle-mdm\/(search|lookup)$/)).toHaveLength(0)
  })

  it('a VIN typed over an unlinked configuration checks against the car it names (KAN-1090)', async () => {
    const user = userEvent.setup()
    install()
    renderOverlay()
    const vin = await screen.findByRole('textbox', { name: (n) => n.startsWith(t('configurator.vehicleLink.vin')) })
    await user.type(vin, CAR_VIN.toLowerCase())
    const field = screen.getByRole('textbox', { name: t('configurator.summary.mileage') })
    await user.clear(field)
    await user.type(field, '35000') // above the configuration's 30'000, below the car's 41'000

    await waitFor(() =>
      expect(screen.getByTestId('mileage-below-last')).toHaveTextContent(t('common.mileage.belowLast', { last: "41'000 km" })),
    )
  })

  it('a VIN naming no record checks against the saved mileage only (KAN-1090)', async () => {
    const user = userEvent.setup()
    const ctx = install()
    renderOverlay()
    const vin = await screen.findByRole('textbox', { name: (n) => n.startsWith(t('configurator.vehicleLink.vin')) })
    await user.type(vin, 'WVWZZZ1KZAW950099')
    await waitFor(() => expect(ctx.backend.callsTo(/^\/configurations\/vehicle-link$/, 'GET')).toHaveLength(1))
    const field = screen.getByRole('textbox', { name: t('configurator.summary.mileage') })
    await user.clear(field)
    await user.type(field, '35000')

    expect(screen.queryByTestId('mileage-below-last')).not.toBeInTheDocument()
    expect(ctx.backend.callsTo(/^\/vehicle-mdm\/veh-1\/odometer-readings$/)).toHaveLength(0)
  })

  it('a first registration that cannot be read keeps the tab and saves nothing (KAN-1045)', async () => {
    const user = userEvent.setup()
    const ctx = install()
    renderOverlay()
    const day = await screen.findByLabelText(t('configurator.summary.firstRegistration'))
    await user.clear(day)
    await user.type(day, '31.02.2021')
    await user.click(screen.getByRole('button', { name: t('configurator.save') }))
    expect(screen.getByText(t('common.dateInput.invalid'))).toBeInTheDocument()
    expect(day).toHaveFocus()
    expect(ctx.saved()).toHaveLength(0)
    // Another tab would take the field, and the refusal with it, off the screen.
    await user.click(screen.getByRole('tab', { name: t('configurator.sections.summary') }))
    expect(day).toHaveValue('31.02.2021')
    expect(day).toHaveFocus()

    await user.clear(day)
    await user.type(day, '15.03.2021')
    await user.click(screen.getByRole('button', { name: t('configurator.save') }))
    await waitFor(() => expect(ctx.saved()).toHaveLength(1))
    expect(ctx.saved()[0]).toMatchObject({ firstRegistrationDate: '2021-03-15' })
  })
})
