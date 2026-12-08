// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useOverlay } from '@nexotec/ui-kit'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { ConfiguratorOverlay } from './ConfiguratorOverlay'
import type { ConfiguratorMode } from '../../configurationOptions'

// KAN-946 (2): «Fahrzeug finden» opened with the focus in the catalogue's search (the embedded
// grid's Action Bar focuses its search on mount, «auto-focused on page load»), not in
// «Fahrzeug identifizieren», the field the phase is about. The kit's overlay layer now opens on
// its content's `data-autofocus` field — after the content's own mount effects.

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

function install() {
  installFakeBackend([
    { method: 'GET', match: /\/catalogue\/brands$/, handler: () => ({ items: [{ name: 'Volkswagen', brandNr: '2', models: ['Golf'] }], state: 'ok' }) },
    { method: 'GET', match: /\/catalogue\/model-groups$/, handler: () => ({ items: [], state: 'ok' }) },
    { method: 'GET', match: /\/catalogue\/facets$/, handler: () => ({ browseAvailable: true, state: 'ok', coded: {}, numeric: {} }) },
    {
      method: 'GET',
      match: /\/catalogue\/variants$/,
      handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false, browseAvailable: true, state: 'ok' }),
    },
    { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
  ])
}

function Host({ allowedModes }: { allowedModes?: ConfiguratorMode[] }) {
  const overlay = useOverlay()
  return (
    <button
      type="button"
      onClick={() =>
        overlay.push({
          key: 'cfg',
          content: (
            <ConfiguratorOverlay initialMode="build" allowedModes={allowedModes} onCommitted={() => {}} onClose={() => overlay.pop()} />
          ),
        })
      }
    >
      open configurator
    </button>
  )
}

const identifyField = () =>
  screen.getByRole('textbox', { name: (name) => name.startsWith(i18n.t('configurator.find.idLabel')) })

describe('«Fahrzeug finden» opens in «Fahrzeug identifizieren» (KAN-946)', () => {
  it('puts the focus in the identification field, not the catalogue search', async () => {
    const user = userEvent.setup()
    install()
    renderWithProviders(<Host />)
    await user.click(screen.getByRole('button', { name: 'open configurator' }))
    await screen.findByText(i18n.t('configurator.find.title'))
    await waitFor(() => expect(document.activeElement).toBe(identifyField()))
  })

  it('does so with the mode switch shown above it too', async () => {
    const user = userEvent.setup()
    install()
    renderWithProviders(<Host allowedModes={['build', 'record']} />)
    await user.click(screen.getByRole('button', { name: 'open configurator' }))
    await screen.findByText(i18n.t('configurator.find.title'))
    await waitFor(() => expect(document.activeElement).toBe(identifyField()))
  })
})
