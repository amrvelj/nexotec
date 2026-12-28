// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useOverlay } from '@nexotec/ui-kit'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { CODED_REFERENCE_ROUTES, catalogueVariant, configurationRead } from '../../test/configuratorFixtures'
import type { ConfigurationRead } from '../../../../api/types'
import type { ConfiguratorMode } from '../../configurationOptions'
import { ConfiguratorOverlay } from './ConfiguratorOverlay'

// KAN-1703 — «Aus dem Katalog aktualisieren» changes only what was ticked: an unsaved entry in
// a field that was not ticked stays in the form and still counts as unsaved; a ticked field takes
// the catalogue's value, also over the advisor's own.

vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize()
    return {
      getVirtualItems: () =>
        Array.from({ length: count }, (_, index) => ({
          index,
          key: index,
          start: index * size,
          size,
        })),
      getTotalSize: () => count * size,
      measure: () => {},
    }
  },
}))

const VIN = 'WVWZZZ1KZAW000002'

function install(answer: ConfigurationRead) {
  return installFakeBackend([
    { method: 'GET', match: /\/catalogue\/brands$/, handler: () => ({ items: [], state: 'ok' }) },
    { method: 'GET', match: /\/catalogue\/model-groups$/, handler: () => ({ items: [], state: 'ok' }) },
    { method: 'GET', match: /\/catalogue\/facets$/, handler: () => ({ browseAvailable: true, state: 'ok', coded: {}, numeric: {} }) },
    {
      method: 'GET',
      match: /\/catalogue\/variants$/,
      handler: () => ({ items: [catalogueVariant()], nextCursor: null, total: 1, totalIsEstimate: false, browseAvailable: true }),
    },
    {
      method: 'GET',
      match: /\/configurations\/cfg-1\/resync$/,
      handler: () => [{ field: 'ps', current: 245, catalogue: 265, overridden: false }],
    },
    { method: 'PATCH', match: /\/configurations\/cfg-1\/resync$/, handler: () => answer },
    { method: 'GET', match: /\/configurations\/vehicle-link/, handler: () => ({ __status: 404, body: { code: 'not_found' } }) },
    ...CODED_REFERENCE_ROUTES,
    { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
  ])
}

function Host({ existing, onClose }: { existing: ConfigurationRead; onClose: () => void }) {
  const overlay = useOverlay()
  return (
    <button
      type="button"
      onClick={() =>
        overlay.push({
          key: 'cfg',
          content: (
            <ConfiguratorOverlay
              allowedModes={['build']}
              existing={existing}
              onCommitted={() => {}}
              onClose={() => {
                onClose()
                overlay.pop()
              }}
            />
          ),
        })
      }
    >
      open configurator
    </button>
  )
}

const vinField = () => screen.getByRole('textbox', { name: (n) => n.startsWith(i18n.t('configurator.vehicleLink.vin')) })
// The label carries a mark once the advisor changed the value; «Gesamt-PS» is another field.
const psField = () => screen.getByLabelText(/^PS\b/, { selector: 'input' })

async function applyResync(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole('button', { name: 'Aus dem Katalog aktualisieren' }))
  const table = await screen.findByTestId('resync-fields')
  await user.click(within(table).getByRole('checkbox'))
  await user.click(screen.getByRole('button', { name: 'Ausgewählte übernehmen' }))
  await waitFor(() => expect(screen.queryByTestId('resync-fields')).toBeNull())
}

describe('ConfiguratorOverlay — «Aus dem Katalog aktualisieren» keeps what was not ticked (KAN-1703)', () => {
  it('an unsaved VIN stays and still counts as unsaved; the ticked PS takes the catalogue, also over a typed one', async () => {
    const user = userEvent.setup()
    const backend = install(configurationRead({ spec: { ps: 265 }, version: 2 }))
    const onClose = vi.fn()
    renderWithProviders(<Host existing={configurationRead()} onClose={onClose} />)
    await user.click(screen.getByRole('button', { name: 'open configurator' }))
    await screen.findByRole('button', { name: i18n.t('configurator.save') })

    await user.clear(psField())
    await user.type(psField(), '300')
    await user.type(vinField(), VIN)
    await applyResync(user)

    expect(backend.callsTo(/\/configurations\/cfg-1\/resync$/, 'PATCH').map((call) => call.body)).toEqual([{ fields: ['ps'] }])
    expect(vinField()).toHaveValue(VIN)
    await waitFor(() => expect(psField()).toHaveValue('265'))

    // Still unsaved: leaving asks «Eingaben verwerfen?».
    await user.click(screen.getByRole('button', { name: i18n.t('common.cancel') }))
    expect(await screen.findByRole('dialog', { name: i18n.t('common.discardQuestion.title') })).toBeInTheDocument()
    expect(onClose).not.toHaveBeenCalled()
  })

  it('nothing typed: the form is the answer, and leaving asks nothing', async () => {
    const user = userEvent.setup()
    install(configurationRead({ spec: { ps: 265 }, version: 2 }))
    const onClose = vi.fn()
    renderWithProviders(<Host existing={configurationRead()} onClose={onClose} />)
    await user.click(screen.getByRole('button', { name: 'open configurator' }))
    await screen.findByRole('button', { name: i18n.t('configurator.save') })
    await applyResync(user)
    await waitFor(() => expect(psField()).toHaveValue('265'))
    await user.click(screen.getByRole('button', { name: i18n.t('common.cancel') }))
    expect(onClose).toHaveBeenCalledTimes(1)
  })
})
