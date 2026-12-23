// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, type FakeRoute } from '../../../../test/fakeBackend'
import { CODED_REFERENCE_ROUTES, catalogueVariant, configurationRead, pickCodedFields } from '../../test/configuratorFixtures'
import { CODED_FIELDS } from '../../configurationOptions'
import { ConfiguratorOverlay } from './ConfiguratorOverlay'

// KAN-1208 (UIR-05 PR 3; ADR-378) — the configurator's save sits in the kit's process bar:
// «Abbrechen» at the left, the coded fields a manual configuration still needs in words, the save
// at the far right — pale until they are picked, never disabled, and the only filled button.

vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize()
    return {
      getVirtualItems: () =>
        Array.from({ length: count }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
    }
  },
}))

function install(): { posted: () => unknown[] } {
  const posted: unknown[] = []
  const routes: FakeRoute[] = [
    { method: 'GET', match: /\/catalogue\/model-groups$/, handler: () => ({ items: [] }) },
    { method: 'GET', match: /\/catalogue\/facets$/, handler: () => ({ browseAvailable: true, coded: {}, numeric: {} }) },
    {
      method: 'GET',
      match: /\/catalogue\/variants$/,
      handler: () => ({ items: [catalogueVariant()], nextCursor: null, total: 1, totalIsEstimate: false, browseAvailable: true }),
    },
    // The resync panel's fields, so its own action renders beside the bar's.
    {
      method: 'GET',
      match: /\/configurations\/cfg-1\/resync$/,
      handler: () => [{ field: 'ps', current: 150, catalogue: 245, overridden: true }],
    },
    ...CODED_REFERENCE_ROUTES,
    { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
    {
      method: 'POST',
      match: /\/configurations$/,
      handler: (req) => {
        posted.push(req.body)
        return { __status: 201, body: configurationRead({ source: 'manual', catalogueVariantId: null }) }
      },
    },
  ]
  installFakeBackend(routes)
  return { posted: () => posted }
}

const bar = () => document.querySelector<HTMLElement>('[data-process-bar]')!
const saveButton = () => screen.getByRole('button', { name: i18n.t('configurator.saveNew') })
const allCoded = () => CODED_FIELDS.map((f) => i18n.t(f.labelKey)).join(', ')

describe('ConfiguratorOverlay — the process bar (KAN-1208)', () => {
  it('names the missing coded fields, pressed early says so in red and goes to the first, then saves once picked', async () => {
    const user = userEvent.setup()
    const ctx = install()
    const onCommitted = vi.fn()
    renderWithProviders(<ConfiguratorOverlay allowedModes={['build']} onCommitted={onCommitted} onClose={vi.fn()} />)
    await user.click(await screen.findByRole('button', { name: i18n.t('configurator.find.manual') }))
    await screen.findByText(i18n.t('configurator.spec.groups.vehicleType'))

    // Grey words while not ready; the save is pale, never disabled.
    expect(bar()).toHaveTextContent(i18n.t('configurator.processBar.stillOpen', { fields: allCoded() }))
    expect(saveButton()).toBeEnabled()
    expect(saveButton()).toHaveAttribute('data-ready', 'false')

    // Away from the specification, an early press brings the user back to the first missing field.
    await user.click(screen.getByRole('tab', { name: i18n.t('configurator.sections.summary') }))
    await user.click(saveButton())
    expect(await within(bar()).findByRole('alert')).toHaveTextContent(i18n.t('configurator.processBar.missing', { fields: allCoded() }))
    await waitFor(() => expect(document.activeElement).toHaveAttribute('data-coded-field', CODED_FIELDS[0].key))
    expect(ctx.posted()).toHaveLength(0)

    await pickCodedFields()
    expect(saveButton()).toHaveAttribute('data-ready', 'true')
    expect(bar()).not.toHaveTextContent(i18n.t('configurator.processBar.stillOpen', { fields: '' }).trim())
    await user.click(saveButton())
    await waitFor(() => expect(ctx.posted()).toHaveLength(1))
    await waitFor(() => expect(onCommitted).toHaveBeenCalled())
  })

  it('a provider configuration is ready at once; «Abbrechen» at the left closes; the save is the only filled button', async () => {
    const user = userEvent.setup()
    install()
    const onClose = vi.fn()
    renderWithProviders(
      <ConfiguratorOverlay allowedModes={['build']} existing={configurationRead()} onCommitted={vi.fn()} onClose={onClose} />,
    )
    const save = await screen.findByRole('button', { name: i18n.t('configurator.save') })
    expect(save).toHaveAttribute('data-ready', 'true')

    const buttons = Array.from(bar().querySelectorAll('button'))
    expect(buttons[0]).toHaveTextContent(i18n.t('common.cancel'))
    expect(buttons[buttons.length - 1]).toBe(save)
    // With the resync panel open, its «Übernehmen» beside the bar's save: still only one filled
    // button. A Mantine Button without a variant is filled and carries no `data-variant`.
    await user.click(screen.getByRole('button', { name: i18n.t('configurator.resync.open') }))
    await screen.findByRole('button', { name: i18n.t('configurator.resync.apply') })
    const filled = Array.from(document.querySelectorAll('.mantine-Button-root')).filter(
      (b) => (b.getAttribute('data-variant') ?? 'filled') === 'filled',
    )
    expect(filled).toEqual([save])

    await user.click(buttons[0])
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('on a host that owns the VIN, an emptied VIN holds the save: the bar names it, an early press says why in the field', async () => {
    const user = userEvent.setup()
    install()
    renderWithProviders(
      <ConfiguratorOverlay
        allowedModes={['build']}
        existing={configurationRead({ vin: 'WVWZZZ1KZAW000001' })}
        hostOwnsVin={{ correctVin: vi.fn(), hint: 'Über «VIN korrigieren»', clearRefused: 'Die VIN kann hier nicht geleert werden.' }}
        onCommitted={vi.fn()}
        onClose={vi.fn()}
      />,
    )
    const save = await screen.findByRole('button', { name: i18n.t('configurator.save') })
    expect(save).toHaveAttribute('data-ready', 'true')
    const vin = screen.getByRole('textbox', { name: (n) => n.startsWith(i18n.t('configurator.vehicleLink.vin')) })
    await user.clear(vin)

    expect(save).toHaveAttribute('data-ready', 'false')
    expect(bar()).toHaveTextContent(i18n.t('configurator.processBar.stillOpen', { fields: i18n.t('configurator.vehicleLink.vin') }))
    await user.click(screen.getByRole('tab', { name: i18n.t('configurator.sections.summary') }))
    await user.click(save)
    expect(await within(bar()).findByRole('alert')).toHaveTextContent(
      i18n.t('configurator.processBar.missing', { fields: i18n.t('configurator.vehicleLink.vin') }),
    )
    expect(await screen.findByText('Die VIN kann hier nicht geleert werden.')).toBeInTheDocument()
    await waitFor(() => expect(document.activeElement).toHaveAttribute('data-configurator-vin'))
  })

  it('finding the car has the same way out, «Abbrechen» at the left of the bar, and no main action', async () => {
    const user = userEvent.setup()
    install()
    const onClose = vi.fn()
    renderWithProviders(<ConfiguratorOverlay allowedModes={['build']} onCommitted={vi.fn()} onClose={onClose} />)
    await screen.findByRole('button', { name: i18n.t('configurator.find.manual') })

    const buttons = Array.from(bar().querySelectorAll('button'))
    expect(buttons).toHaveLength(1)
    expect(buttons[0]).toHaveTextContent(i18n.t('common.cancel'))
    await user.click(buttons[0])
    expect(onClose).toHaveBeenCalledTimes(1)
  })
})

// KAN-1263 — the stock take-in draws the first step itself and goes on to a step of its own after
// the save. Both are the host's to pass; a host that passes neither (the offer, the valuation, the
// workshop) keeps the configurator's own first step and its own words on the save.
describe('ConfiguratorOverlay — a host\'s own first step and word for the save (KAN-1263)', () => {
  it('without them: the configurator\'s first step, and «Konfiguration speichern»', async () => {
    const user = userEvent.setup()
    install()
    renderWithProviders(<ConfiguratorOverlay allowedModes={['record']} onCommitted={vi.fn()} onClose={vi.fn()} />)

    expect(await screen.findByRole('heading', { name: i18n.t('configurator.find.title') })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: i18n.t('configurator.find.manual') }))
    expect(await screen.findByRole('button', { name: i18n.t('configurator.saveNew') })).toBeInTheDocument()
  })

  it('with them: the host\'s step gets the overlay\'s handlers, and the save reads as the host says', async () => {
    const user = userEvent.setup()
    const ctx = install()
    const onCommitted = vi.fn()
    renderWithProviders(
      <ConfiguratorOverlay
        allowedModes={['record']}
        findPhase={({ startManual, mode }) => (
          <button type="button" onClick={startManual}>
            {`host step: ${mode}`}
          </button>
        )}
        commitLabel="Weiter"
        onCommitted={onCommitted}
        onClose={vi.fn()}
      />,
    )

    expect(screen.queryByRole('heading', { name: i18n.t('configurator.find.title') })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'host step: record' }))
    await pickCodedFields()
    expect(screen.queryByRole('button', { name: i18n.t('configurator.saveNew') })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Weiter' }))

    // «Weiter» is the same save: the configuration is created, then handed to the host.
    await waitFor(() => expect(onCommitted).toHaveBeenCalledTimes(1))
    expect(ctx.posted()).toHaveLength(1)
  })
})
