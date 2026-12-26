// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { catalogueVariant, CODED_REFERENCE_ROUTES } from '../../test/configuratorFixtures'
import { CatalogueBrowseGrid } from './CatalogueBrowseGrid'

// KAN-1604 (Anto, 2026-12-25, option A): on the catalogue grid a coded value the provider sent and Nexotec has not
// mapped reads «Unbekannt (Code 11)» with its hint; one the provider did not send keeps its dash.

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

afterEach(async () => {
  await i18n.changeLanguage('de')
})

const TEXTS = {
  de: ['Unbekannt (Code 11)', 'Vom Anbieter geliefert, wird von Nexotec zugeordnet'],
  fr: ['Inconnu (code 11)', 'Transmis par le fournisseur, sera attribué par Nexotec'],
  it: ['Sconosciuto (codice 11)', 'Trasmesso dal fornitore, sarà associato da Nexotec'],
  en: ['Unknown (code 11)', 'Sent by the provider, will be mapped by Nexotec'],
} as const

const BODY = { de: 'Limousine', fr: 'Berline', it: 'Berlina', en: 'Sedan' } as const

function renderGrid(onSelect = vi.fn()) {
  installFakeBackend([
    { method: 'GET', match: /\/catalogue\/brands$/, handler: () => ({ items: [{ name: 'Volkswagen', brandNr: '2', models: ['Golf'] }], state: 'ok' }) },
    { method: 'GET', match: /\/catalogue\/model-groups$/, handler: () => ({ items: [], state: 'ok' }) },
    { method: 'GET', match: /\/catalogue\/facets$/, handler: () => ({ browseAvailable: true, state: 'ok', coded: {}, numeric: {} }) },
    {
      method: 'GET',
      match: /\/catalogue\/variants$/,
      handler: () => ({
        items: [
          // The fuel was sent and is not mapped, the gearbox was not sent, the body style is mapped.
          catalogueVariant({ id: 'v1', variantName: 'Golf eHybrid', fuelType: null, transmission: null, bodyStyle: 'sedan', unmappedCodes: [{ field: 'fuelType', code: '11' }] }),
        ],
        nextCursor: null, total: 1, totalIsEstimate: false, browseAvailable: true, state: 'ok',
      }),
    },
    ...CODED_REFERENCE_ROUTES,
    { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
  ])
  renderWithProviders(<CatalogueBrowseGrid mode="build" onSelectVariant={onSelect} />, { route: '/catalogue?brand=Volkswagen' })
  return onSelect
}

/** The variant's row, read by its headings: a cell's text under its column's title. */
async function cellUnder(headingKey: string): Promise<HTMLElement> {
  const row = (await screen.findByText('Golf eHybrid')).closest<HTMLElement>('[role="row"]')!
  const headings = screen.getAllByRole('columnheader').map((heading) => heading.textContent)
  const index = headings.findIndex((text) => text?.startsWith(i18n.t(headingKey)))
  expect(index).toBeGreaterThanOrEqual(0)
  return within(row).getAllByRole('cell')[index]
}

describe('CatalogueBrowseGrid — a code Nexotec has not mapped (KAN-1604)', () => {
  it.each(Object.entries(TEXTS))('says it with its hint in %s; what was not sent keeps its dash', async (language, [text, hint]) => {
    await i18n.changeLanguage(language)
    const user = userEvent.setup()
    const onSelect = renderGrid()

    const fuel = await cellUnder('catalogueBrowse.columns.fuelType')
    expect(fuel).toHaveTextContent(new RegExp(`^${text.replace(/[()]/g, '\\$&')}$`))
    // The body style is mapped: its label once the lists have answered, and no hint.
    const body = await cellUnder('catalogueBrowse.columns.bodyStyle')
    await waitFor(() => expect(body).toHaveTextContent(BODY[language as keyof typeof TEXTS]))
    expect(within(body).queryByRole('img')).not.toBeInTheDocument()
    expect(await cellUnder('catalogueBrowse.columns.transmission')).toHaveTextContent(/^—$/)

    // Its column starts wide enough for the whole text; the browser's proof is `catalogueBrowseNewGrid.layout.ts`.
    const floorOf = (cell: HTMLElement) => Number(/(\d+)px\)/.exec(cell.style.minWidth)?.[1])
    expect(floorOf(body)).toBe(120)
    expect(floorOf(fuel)).toBeGreaterThan(8 * text.length)

    const icon = within(fuel).getByRole('img', { name: i18n.t('common.fieldHintIcon') })
    await user.hover(icon)
    expect(await screen.findByRole('tooltip')).toHaveTextContent(hint)
    // The icon is the cell's own control: pressing it does not pick the car, the text does.
    await user.click(icon)
    expect(onSelect).not.toHaveBeenCalled()
    await user.click(within(fuel).getByText(text))
    expect(onSelect).toHaveBeenCalledOnce()
  })
})
