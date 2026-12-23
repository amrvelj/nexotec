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
      leaveTo={noop}
    />,
    { route: '/?brand=Volkswagen' },
  )
}

// KAN-917, KAN-932: an empty «Neuwagen» page points to the «Nur aktuelle Modelle» switch
// beside it, whatever modes the host offers — the offer workspace offers «Neuwagen» alone.
describe('ConfiguratorFindPhase empty «Neuwagen» page (KAN-917, KAN-932)', () => {
  const text = () =>
    `${i18n.t('catalogueBrowse.emptyStateBuild.description')} ${i18n.t('catalogueBrowse.emptyStateBuild.currentOnlyHint')}`

  it('offering «Neuwagen» alone, says no version is built, points to the switch it shows, and no mode switch', async () => {
    renderFindPhase(['build'])

    expect(await screen.findByText(text())).toBeInTheDocument()
    expect(screen.getByRole('switch', { name: i18n.t('catalogueBrowse.drilldown.currentOnly') })).toBeChecked()
    expect(screen.queryByRole('radiogroup', { name: i18n.t('configurator.mode.label') })).not.toBeInTheDocument()
  })

  it('offering both modes, shows the mode switch and the same hint', async () => {
    renderFindPhase(['build', 'record'])

    expect(await screen.findByText(text())).toBeInTheDocument()
    expect(screen.getByRole('radiogroup', { name: i18n.t('configurator.mode.label') })).toBeInTheDocument()
  })
})
