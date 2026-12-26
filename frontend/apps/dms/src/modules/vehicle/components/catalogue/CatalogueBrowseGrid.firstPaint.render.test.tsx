// @vitest-environment jsdom
import { describe, it } from 'vitest'
import i18n from '../../../../i18n'
import { expectDefaultColumnsFromTheFirstPaint } from '../../../../test/gridFirstPaint'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { CatalogueBrowseGrid } from './CatalogueBrowseGrid'

// KAN-946: the catalogue's own columns carry the registry's defaults as their fallback, so this
// grid never lost its headings while the served schema was out; held here so that it stays so.
describe('CatalogueBrowseGrid', () => {
  it('shows its default columns before the served schema has answered', async () => {
    await expectDefaultColumnsFromTheFirstPaint({
      path: '/v1/catalogue/variants',
      schemaPath: /^\/catalogue\/variants\/grid-schema$/,
      listPath: /^\/catalogue\/variants$/,
      routes: [
        { match: /\/catalogue\/brands$/, handler: () => ({ items: [{ name: 'Volkswagen', brandNr: '2', models: ['Golf'] }], state: 'ok' }) },
        { match: /\/catalogue\/model-groups$/, handler: () => ({ items: [], state: 'ok' }) },
        { match: /\/catalogue\/facets$/, handler: () => ({ browseAvailable: true, state: 'ok', coded: {}, numeric: {} }) },
        {
          match: /\/catalogue\/variants$/,
          handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false, browseAvailable: true, state: 'ok' }),
        },
        { match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
      ],
      open: () => void renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: '/catalogue?brand=Volkswagen' }),
      defaults: [i18n.t('catalogueBrowse.columns.fuelType'), i18n.t('catalogueBrowse.columns.ps'), i18n.t('catalogueBrowse.columns.doors')],
    })
  })
})
