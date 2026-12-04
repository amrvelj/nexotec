// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { ConfiguratorFindPhase } from './ConfiguratorFindPhase'
import type { ConfiguratorMode } from '../../configurationOptions'

// jsdom has no layout → TanStack Virtual renders zero rows (as in the grid's own test).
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

const noop = () => {}

function renderFindPhase(allowedModes: ConfiguratorMode[]) {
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
  renderWithProviders(
    <ConfiguratorFindPhase
      allowedModes={allowedModes}
      mode="build"
      setMode={noop}
      error={null}
      startFromIdentification={noop}
      onReuse={noop}
      setVinInput={noop}
      identificationPrefill=""
      startManual={noop}
      startFromVariant={noop}
      onClose={noop}
    />,
    { route: '/?brand=Volkswagen' },
  )
}

// KAN-917: an empty «Neuwagen» page points to «Gebrauchtwagen» only where the host
// shows that switch — the offer workspace opens the configurator with «Neuwagen» alone.
describe('ConfiguratorFindPhase empty «Neuwagen» page (KAN-917)', () => {
  it('offering «Neuwagen» alone, says no version is built and names no switch it does not show', async () => {
    renderFindPhase(['build'])

    expect(await screen.findByText(i18n.t('catalogueBrowse.emptyStateBuild.description'))).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('catalogueBrowse.emptyStateBuild.recordHint'), { exact: false })).not.toBeInTheDocument()
    expect(screen.queryByRole('radiogroup', { name: i18n.t('configurator.mode.label') })).not.toBeInTheDocument()
  })

  it('offering both modes, shows the switch and points to «Gebrauchtwagen»', async () => {
    renderFindPhase(['build', 'record'])

    const text = `${i18n.t('catalogueBrowse.emptyStateBuild.description')} ${i18n.t('catalogueBrowse.emptyStateBuild.recordHint')}`
    expect(await screen.findByText(text)).toBeInTheDocument()
  })
})
