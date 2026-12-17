// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MantineProvider } from '@mantine/core'
import { testTheme } from '../../../../test/testTheme'
import i18n from '../../../../i18n'
import { OptionsTab, type OptionsTabProps } from './OptionsTab'
import type {
  CatalogueOptionRead,
  CatalogueOptionRelationRead,
  CatalogueSpecificationRead,
  ConfigurationOptionInput,
} from '../../../../api/types'
import { detailsPresent } from '../../test/catalogueDetails'
import { optionMatchesSearch } from './optionSearch'
import { formatCurrencyChf } from '../../../../utils/format'

// KAN-43 (C-E) exit criteria 1-3, 5: grouped options with relations
// inline, a conflicting selection warns and proceeds (never blocks), a
// package offers its contents, and a missing entitlement explains itself
// on screen rather than rendering an empty panel.

const PACK: CatalogueOptionRead = {
  id: 'opt-pack',
  optionCode: 'WNTR',
  description: 'Winter package',
  optionGroup: 'comfort',
  price: '450.00',
  isIncluded: false,
  isPackage: true,
  equipmentFeatures: [],
}
const CHILD: CatalogueOptionRead = {
  id: 'opt-child',
  optionCode: 'HEAT',
  description: 'Heated seats',
  optionGroup: 'comfort',
  price: '300.00',
  isIncluded: false,
  isPackage: false,
  equipmentFeatures: [],
}
const INCLUDED: CatalogueOptionRead = {
  id: 'opt-ac',
  optionCode: 'AC',
  description: 'Air conditioning',
  optionGroup: 'comfort',
  price: '0.00',
  isIncluded: true,
  isPackage: false,
  equipmentFeatures: ['air_conditioning'],
}
const SPORT: CatalogueOptionRead = {
  id: 'opt-sport',
  optionCode: 'SPORT',
  description: 'Sport seats',
  optionGroup: 'interior',
  price: '900.00',
  isIncluded: false,
  isPackage: false,
  equipmentFeatures: [],
}
const FOG: CatalogueOptionRead = {
  id: 'opt-fog',
  optionCode: 'FOG',
  description: 'Fog lights',
  optionGroup: 'exterior',
  price: '200.00',
  isIncluded: false,
  isPackage: false,
  equipmentFeatures: [],
}

// A second, independent package/child pair (finding: two simultaneous
// package offers must not clobber each other).
const PACK2: CatalogueOptionRead = {
  id: 'opt-pack2',
  optionCode: 'CITY',
  description: 'City package',
  optionGroup: 'comfort',
  price: '350.00',
  isIncluded: false,
  isPackage: true,
  equipmentFeatures: [],
}
const CHILD2: CatalogueOptionRead = {
  id: 'opt-child2',
  optionCode: 'PARK',
  description: 'Park assist',
  optionGroup: 'comfort',
  price: '400.00',
  isIncluded: false,
  isPackage: false,
  equipmentFeatures: [],
}

// A nested package chain (finding: accepting an outer package's offer must
// still offer an inner package's own missing contents).
const OUTER: CatalogueOptionRead = {
  id: 'opt-outer',
  optionCode: 'OUTER',
  description: 'Outer package',
  optionGroup: 'comfort',
  price: '1000.00',
  isIncluded: false,
  isPackage: true,
  equipmentFeatures: [],
}
const MID: CatalogueOptionRead = {
  id: 'opt-mid',
  optionCode: 'MID',
  description: 'Mid package',
  optionGroup: 'comfort',
  price: '500.00',
  isIncluded: false,
  isPackage: true,
  equipmentFeatures: [],
}
const DEEP: CatalogueOptionRead = {
  id: 'opt-deep',
  optionCode: 'DEEP',
  description: 'Deep option',
  optionGroup: 'comfort',
  price: '100.00',
  isIncluded: false,
  isPackage: false,
  equipmentFeatures: [],
}

const RELATIONS: CatalogueOptionRelationRead[] = [
  {
    fromOptionId: 'opt-pack',
    toOptionId: 'opt-child',
    toOptionCode: 'HEAT',
    toOptionDescription: 'Heated seats',
    relationType: 'contains',
    priceInCombination: null,
  },
  {
    fromOptionId: 'opt-sport',
    toOptionId: 'opt-fog',
    toOptionCode: 'FOG',
    toOptionDescription: 'Fog lights',
    relationType: 'excludes',
    priceInCombination: null,
  },
]

const GROUP_LABELS: Record<string, string> = { comfort: 'Comfort', interior: 'Interior', exterior: 'Exterior' }
const FEATURE_LABELS: Record<string, string> = { air_conditioning: 'Air conditioning', navigation: 'Navigation' }

function buildSpec(over: Partial<CatalogueSpecificationRead> = {}): CatalogueSpecificationRead {
  return {
    hasCatalogueMatch: true,
    hasProviderConnection: true,
    packagesAvailable: true,
    imagesAvailable: true,
    dealerCanUploadImages: false,
    details: detailsPresent,
    options: [PACK, CHILD, INCLUDED, SPORT, FOG],
    colours: [],
    tyreSpecs: [],
    images: [],
    optionRelations: RELATIONS,
    ...over,
  }
}

function toInput(option: CatalogueOptionRead): ConfigurationOptionInput {
  return {
    variantOptionId: option.id,
    optionCode: option.optionCode,
    description: option.description,
    optionGroup: option.optionGroup,
    price: option.price,
    isIncluded: option.isIncluded,
    isPackage: option.isPackage,
    selected: true,
    equipmentFeatures: [...option.equipmentFeatures],
  }
}

function defaultProps(props: Partial<OptionsTabProps> = {}): OptionsTabProps {
  return {
    spec: buildSpec(),
    isLoading: false,
    isError: false,
    isManual: false,
    mode: 'build',
    selected: new Map(),
    onToggle: vi.fn(),
    onAddPackageContents: vi.fn(),
    onUpdateFeatures: vi.fn(),
    optionGroupLabel: (code) => GROUP_LABELS[code] ?? code,
    optionGroupOrder: [],
    equipmentFeatureLabel: (code) => FEATURE_LABELS[code] ?? code,
    equipmentFeatureOptions: [{ value: 'navigation', label: 'Navigation' }],
    ...props,
  }
}

function renderTab(props: Partial<OptionsTabProps> = {}) {
  const resolved = defaultProps(props)
  const utils = render(
    <MantineProvider theme={testTheme}>
      <OptionsTab {...resolved} />
    </MantineProvider>,
  )
  const rerenderWith = (over: Partial<OptionsTabProps>) => {
    const next = { ...resolved, ...over }
    utils.rerender(
      <MantineProvider theme={testTheme}>
        <OptionsTab {...next} />
      </MantineProvider>,
    )
  }
  return {
    onToggle: resolved.onToggle as ReturnType<typeof vi.fn>,
    onAddPackageContents: resolved.onAddPackageContents as ReturnType<typeof vi.fn>,
    onUpdateFeatures: resolved.onUpdateFeatures as ReturnType<typeof vi.fn>,
    rerenderWith,
  }
}

describe('OptionsTab', () => {
  it('groups options by optionGroup with resolved labels', () => {
    renderTab()
    expect(screen.getByText('Comfort')).toBeInTheDocument()
    expect(screen.getByText('Interior')).toBeInTheDocument()
    expect(screen.getByText('Exterior')).toBeInTheDocument()
    expect(screen.getByText('Winter package')).toBeInTheDocument()
    expect(screen.getByText('Sport seats')).toBeInTheDocument()
  })

  it('checking a plain option calls onToggle with the catalogue row', async () => {
    const user = userEvent.setup()
    const { onToggle } = renderTab()
    const sportRow = screen.getByTestId('option-row-opt-sport')
    await user.click(within(sportRow).getByRole('checkbox'))
    expect(onToggle).toHaveBeenCalledWith(SPORT)
  })

  it('checking a package with unselected contents offers to add them, never silently', async () => {
    const user = userEvent.setup()
    const { onAddPackageContents } = renderTab()
    const packRow = screen.getByTestId('option-row-opt-pack')
    await user.click(within(packRow).getByRole('checkbox'))

    const offer = await screen.findByTestId('package-offer-opt-pack')
    expect(within(offer).getByText(/Heated seats/)).toBeInTheDocument()

    await user.click(within(offer).getByRole('button', { name: i18n.t('configurator.options.packageOffer.add') }))
    expect(onAddPackageContents).toHaveBeenCalledWith([CHILD])
  })

  it('skipping the package offer never adds the contents', async () => {
    const user = userEvent.setup()
    const { onAddPackageContents } = renderTab()
    const packRow = screen.getByTestId('option-row-opt-pack')
    await user.click(within(packRow).getByRole('checkbox'))
    const offer = await screen.findByTestId('package-offer-opt-pack')

    await user.click(within(offer).getByRole('button', { name: i18n.t('configurator.options.packageOffer.skip') }))
    expect(onAddPackageContents).not.toHaveBeenCalled()
    expect(screen.queryByTestId('package-offer-opt-pack')).not.toBeInTheDocument()
  })

  it('unchecking a package retracts its own pending offer, so accepting it afterwards is impossible', async () => {
    const user = userEvent.setup()
    const { onAddPackageContents, rerenderWith } = renderTab()
    const packRow = screen.getByTestId('option-row-opt-pack')

    await user.click(within(packRow).getByRole('checkbox'))
    await screen.findByTestId('package-offer-opt-pack')

    // The advisor's own click doesn't mutate `selected` (it's a prop,
    // owned by the parent in real life) — simulate the parent committing
    // the check before the advisor unchecks it again.
    rerenderWith({ selected: new Map([[PACK.id, toInput(PACK)]]) })
    const checkedPackRow = screen.getByTestId('option-row-opt-pack')
    await user.click(within(checkedPackRow).getByRole('checkbox'))

    expect(screen.queryByTestId('package-offer-opt-pack')).not.toBeInTheDocument()
    expect(onAddPackageContents).not.toHaveBeenCalled()
  })

  it('two packages checked in sequence each keep their own pending offer', async () => {
    const user = userEvent.setup()
    const spec = buildSpec({
      options: [PACK, CHILD, PACK2, CHILD2, INCLUDED, SPORT, FOG],
      optionRelations: [
        ...RELATIONS,
        {
          fromOptionId: 'opt-pack2',
          toOptionId: 'opt-child2',
          toOptionCode: 'PARK',
          toOptionDescription: 'Park assist',
          relationType: 'contains',
          priceInCombination: null,
        },
      ],
    })
    const { rerenderWith } = renderTab({ spec })

    await user.click(within(screen.getByTestId('option-row-opt-pack')).getByRole('checkbox'))
    await screen.findByTestId('package-offer-opt-pack')

    rerenderWith({ spec, selected: new Map([[PACK.id, toInput(PACK)]]) })
    await user.click(within(screen.getByTestId('option-row-opt-pack2')).getByRole('checkbox'))

    // Both offers must still be showing — checking the second package
    // must not silently discard the first package's still-unanswered one.
    expect(screen.getByTestId('package-offer-opt-pack')).toBeInTheDocument()
    expect(await screen.findByTestId('package-offer-opt-pack2')).toBeInTheDocument()
  })

  it('accepting an outer package offer also offers a nested package’s own missing contents', async () => {
    const user = userEvent.setup()
    const spec = buildSpec({
      options: [OUTER, MID, DEEP, INCLUDED, SPORT, FOG],
      optionRelations: [
        {
          fromOptionId: 'opt-outer',
          toOptionId: 'opt-mid',
          toOptionCode: 'MID',
          toOptionDescription: 'Mid package',
          relationType: 'contains',
          priceInCombination: null,
        },
        {
          fromOptionId: 'opt-mid',
          toOptionId: 'opt-deep',
          toOptionCode: 'DEEP',
          toOptionDescription: 'Deep option',
          relationType: 'contains',
          priceInCombination: null,
        },
      ],
    })
    const { onAddPackageContents } = renderTab({ spec })

    await user.click(within(screen.getByTestId('option-row-opt-outer')).getByRole('checkbox'))
    const outerOffer = await screen.findByTestId('package-offer-opt-outer')
    expect(within(outerOffer).getByText(/Mid package/)).toBeInTheDocument()

    await user.click(within(outerOffer).getByRole('button', { name: i18n.t('configurator.options.packageOffer.add') }))
    expect(onAddPackageContents).toHaveBeenCalledWith([MID])

    const midOffer = await screen.findByTestId('package-offer-opt-mid')
    expect(within(midOffer).getByText(/Deep option/)).toBeInTheDocument()
  })

  it('does not offer a package whose contents are already selected', async () => {
    const user = userEvent.setup()
    const selected = new Map([[CHILD.id, toInput(CHILD)]])
    renderTab({ selected })
    const packRow = screen.getByTestId('option-row-opt-pack')
    await user.click(within(packRow).getByRole('checkbox'))
    expect(screen.queryByTestId('package-offer-opt-pack')).not.toBeInTheDocument()
  })

  it('ADR-072 — a conflicting selection warns but is never blocked, and the warning is dismissible', async () => {
    const user = userEvent.setup()
    const selected = new Map([
      [SPORT.id, toInput(SPORT)],
      [FOG.id, toInput(FOG)],
    ])
    renderTab({ selected })

    const warning = await screen.findByTestId('options-conflict-warning')
    expect(within(warning).getByText(/Sport seats/)).toBeInTheDocument()
    expect(within(warning).getByText(/Fog lights/)).toBeInTheDocument()

    // Both checkboxes stay checked — the warning never unchecks anything.
    const sportRow = screen.getByTestId('option-row-opt-sport')
    const fogRow = screen.getByTestId('option-row-opt-fog')
    expect(within(sportRow).getByRole('checkbox')).toBeChecked()
    expect(within(fogRow).getByRole('checkbox')).toBeChecked()

    await user.click(within(warning).getByRole('button', { name: i18n.t('configurator.options.conflict.dismiss') }))
    expect(screen.queryByTestId('options-conflict-warning')).not.toBeInTheDocument()
  })

  it('a dismissed conflict reappears once it disappears and is recreated (it is a fresh occurrence, not the same one)', async () => {
    const user = userEvent.setup()
    const { rerenderWith } = renderTab({
      selected: new Map([
        [SPORT.id, toInput(SPORT)],
        [FOG.id, toInput(FOG)],
      ]),
    })
    const warning = await screen.findByTestId('options-conflict-warning')
    await user.click(within(warning).getByRole('button', { name: i18n.t('configurator.options.conflict.dismiss') }))
    expect(screen.queryByTestId('options-conflict-warning')).not.toBeInTheDocument()

    // Unchecking Fog lights genuinely resolves the conflict — still hidden.
    rerenderWith({ selected: new Map([[SPORT.id, toInput(SPORT)]]) })
    expect(screen.queryByTestId('options-conflict-warning')).not.toBeInTheDocument()

    // Rechecking Fog lights recreates the identical Sport/Fog pair — this
    // is a fresh occurrence and must be shown again, not silently
    // suppressed by the earlier dismissal of the same pair.
    rerenderWith({
      selected: new Map([
        [SPORT.id, toInput(SPORT)],
        [FOG.id, toInput(FOG)],
      ]),
    })
    expect(screen.getByTestId('options-conflict-warning')).toBeInTheDocument()
  })

  it('dismissing two independent conflicts together keeps the untouched one hidden after the other resolves', async () => {
    const user = userEvent.setup()
    // A second, independent excludes pair sharing no options with Sport/Fog.
    const spec = buildSpec({
      optionRelations: [
        ...RELATIONS,
        {
          fromOptionId: 'opt-pack',
          toOptionId: 'opt-ac',
          toOptionCode: 'AC',
          toOptionDescription: 'Air conditioning',
          relationType: 'excludes',
          priceInCombination: null,
        },
      ],
    })
    const { rerenderWith } = renderTab({
      spec,
      selected: new Map([
        [SPORT.id, toInput(SPORT)],
        [FOG.id, toInput(FOG)],
        [PACK.id, toInput(PACK)],
      ]),
    })
    const warning = await screen.findByTestId('options-conflict-warning')
    await user.click(within(warning).getByRole('button', { name: i18n.t('configurator.options.conflict.dismiss') }))
    expect(screen.queryByTestId('options-conflict-warning')).not.toBeInTheDocument()

    // Resolve only the Sport/Fog pair — the independent Pack/AC pair is
    // still selected and still conflicting, and must stay dismissed.
    rerenderWith({
      spec,
      selected: new Map([
        [FOG.id, toInput(FOG)],
        [PACK.id, toInput(PACK)],
      ]),
    })
    expect(screen.queryByTestId('options-conflict-warning')).not.toBeInTheDocument()
  })

  it('an included option shows an Included badge, no checkbox, and no price even in build mode', () => {
    renderTab()
    const row = screen.getByTestId('option-row-opt-ac')
    // "Air conditioning" appears twice: the row description and the
    // equipment-feature chip below it.
    expect(within(row).getAllByText('Air conditioning')).toHaveLength(2)
    expect(within(row).getByText(i18n.t('configurator.options.included'))).toBeInTheDocument()
    expect(within(row).queryByRole('checkbox')).not.toBeInTheDocument()
    expect(within(row).queryByText(/CHF/)).not.toBeInTheDocument()
  })

  it('equipment-feature chips render for an included option and can be removed', async () => {
    const user = userEvent.setup()
    const { onUpdateFeatures } = renderTab()
    const row = screen.getByTestId('option-row-opt-ac')
    expect(within(row).getAllByText('Air conditioning')).toHaveLength(2)

    await user.click(within(row).getByRole('button', { name: i18n.t('common.remove') }))
    expect(onUpdateFeatures).toHaveBeenCalledWith('opt-ac', [])
  })

  it('adding a feature via the picker calls onUpdateFeatures with the new code appended', async () => {
    const user = userEvent.setup()
    const selected = new Map([[SPORT.id, toInput(SPORT)]])
    const { onUpdateFeatures } = renderTab({ selected })
    const row = screen.getByTestId('option-row-opt-sport')
    const picker = within(row).getByPlaceholderText(i18n.t('configurator.options.addFeature'))
    await user.click(picker)
    await user.click(await screen.findByRole('option', { name: 'Navigation' }))
    expect(onUpdateFeatures).toHaveBeenCalledWith('opt-sport', ['navigation'])
  })

  it('without the packages entitlement, options render as a flat list with the entitlement notice and no relations', () => {
    const flatSpec = buildSpec({
      packagesAvailable: false,
      optionRelations: [],
      options: [PACK, CHILD, INCLUDED, SPORT, FOG].map((o) => ({ ...o, optionGroup: null })),
    })
    renderTab({ spec: flatSpec })
    expect(screen.getByTestId('options-entitlement-notice')).toBeInTheDocument()
    expect(screen.queryByText('Comfort')).not.toBeInTheDocument()
    expect(screen.queryByText(/Excludes|Contains|Contained in/)).not.toBeInTheDocument()
    expect(screen.getByText('Winter package')).toBeInTheDocument()
  })

  it('a manual (off-catalogue) configuration shows only the no-catalogue-variant message', () => {
    renderTab({ isManual: true })
    expect(screen.getByTestId('options-no-catalogue-variant')).toBeInTheDocument()
    expect(screen.queryByText('Winter package')).not.toBeInTheDocument()
  })

  it('shows a loading state while the specification query is in flight', () => {
    renderTab({ isLoading: true, spec: undefined })
    expect(screen.getByText(i18n.t('common.loading'))).toBeInTheDocument()
  })

  it('shows an error message instead of a stuck spinner when the specification query fails', () => {
    renderTab({ isError: true, spec: undefined })
    expect(screen.getByTestId('options-load-error')).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('common.loading'))).not.toBeInTheDocument()
  })

  it('shows an empty-state message when the variant has no options', () => {
    renderTab({ spec: buildSpec({ options: [] }) })
    expect(screen.getByText(i18n.t('configurator.options.empty'))).toBeInTheDocument()
  })
})

// KAN-211 / KAN-212 (ADR-123): the detail's own load state on screen —
// a licence gap or a failed request is said, never shown as «no options».
describe('OptionsTab — per-detail state (KAN-211, KAN-212)', () => {
  it('says «Nicht in Ihrem Vertrag» instead of the empty state when the licence refused the options', () => {
    renderTab({
      spec: buildSpec({ options: [], details: { ...detailsPresent, options: { state: 'notInContract', loadedAt: '2026-11-08T10:00:00Z', note: 'entitlement_absent' } } }),
    })
    const notice = screen.getByTestId('detail-state-options')
    expect(notice).toHaveTextContent(i18n.t('configurator.details.notInContract.title'))
    expect(screen.queryByText(i18n.t('configurator.options.empty'))).not.toBeInTheDocument()
  })

  it('says the provider did not answer, with the note for support, and that the next open retries', () => {
    renderTab({
      spec: buildSpec({
        options: [],
        details: { ...detailsPresent, options: { state: 'unavailable', loadedAt: '2026-11-08T10:00:00Z', note: 'ProviderGatewayError' } },
      }),
    })
    const notice = screen.getByTestId('detail-state-options')
    expect(notice).toHaveTextContent(i18n.t('configurator.details.unavailable.title'))
    expect(notice).toHaveTextContent(i18n.t('configurator.details.unavailable.body'))
    // A failure's class name is for the call log, never the screen (i18n rule).
    expect(notice).not.toHaveTextContent('ProviderGatewayError')
  })

  it('says «noch nicht geladen» for a Betrieb that never asked', () => {
    renderTab({ spec: buildSpec({ options: [], details: { ...detailsPresent, options: { state: 'notLoaded' } } }) })
    expect(screen.getByTestId('detail-state-options')).toHaveTextContent(i18n.t('configurator.details.notLoaded.title'))
  })

  it('keeps the stale list visible under the notice when a reload failed', () => {
    renderTab({
      spec: buildSpec({ details: { ...detailsPresent, options: { state: 'unavailable', loadedAt: '2026-11-08T10:00:00Z' } } }),
    })
    expect(screen.getByTestId('detail-state-options')).toBeInTheDocument()
    expect(screen.getByText('Winter package')).toBeInTheDocument()
  })

  it('renders nothing about the state when the options are loaded', () => {
    renderTab()
    expect(screen.queryByTestId('detail-state-options')).not.toBeInTheDocument()
  })

  it('follows the UI language', async () => {
    await i18n.changeLanguage('fr')
    try {
      renderTab({ spec: buildSpec({ options: [], details: { ...detailsPresent, options: { state: 'notInContract', loadedAt: '2026-11-08T10:00:00Z', note: 'entitlement_absent' } } }) })
      expect(screen.getByTestId('detail-state-options')).toHaveTextContent('Pas dans votre contrat')
    } finally {
      await i18n.changeLanguage('de')
    }
  })
})

// KAN-211 (Anto, 2026-11-08): «I want to see all options and I want to be
// able to search by them and their codes».
describe('OptionsTab — search by text and code (KAN-211)', () => {
  const CODED = { ...FOG, manufacturerCode: 'PXA' }

  it('shows the manufacturer code beside the option', () => {
    renderTab({ spec: buildSpec({ options: [CODED, SPORT] }) })
    const row = screen.getByTestId(`option-row-${CODED.id}`)
    expect(within(row).getByText('PXA')).toBeInTheDocument()
  })

  it('narrows the list to options whose text matches, hiding emptied groups', async () => {
    const user = userEvent.setup()
    renderTab({ spec: buildSpec({ options: [CODED, SPORT, INCLUDED] }) })
    await user.type(screen.getByTestId('options-search'), 'sport')
    expect(screen.getByText('Sport seats')).toBeInTheDocument()
    expect(screen.queryByText('Fog lights')).not.toBeInTheDocument()
    expect(screen.queryByText('Air conditioning')).not.toBeInTheDocument()
    expect(screen.queryByText('Exterior')).not.toBeInTheDocument() // the group with no match
  })

  it('finds an option by its manufacturer code, case-insensitively', async () => {
    const user = userEvent.setup()
    renderTab({ spec: buildSpec({ options: [CODED, SPORT] }) })
    await user.type(screen.getByTestId('options-search'), 'pxa')
    expect(screen.getByText('Fog lights')).toBeInTheDocument()
    expect(screen.queryByText('Sport seats')).not.toBeInTheDocument()
  })

  it('says so when nothing matches, and the list comes back when the search is cleared', async () => {
    const user = userEvent.setup()
    renderTab({ spec: buildSpec({ options: [CODED, SPORT] }) })
    const search = screen.getByTestId('options-search')
    await user.type(search, 'zzz')
    expect(screen.getByTestId('options-no-matches')).toBeInTheDocument()
    await user.clear(search)
    expect(screen.queryByTestId('options-no-matches')).not.toBeInTheDocument()
    expect(screen.getByText('Sport seats')).toBeInTheDocument()
  })

  it('matches text, manufacturer code or auto-i key; a blank search matches everything', () => {
    expect(optionMatchesSearch(CODED, '')).toBe(true)
    expect(optionMatchesSearch(CODED, '  ')).toBe(true)
    expect(optionMatchesSearch(CODED, 'FOG')).toBe(true) // optionCode
    expect(optionMatchesSearch(CODED, 'lights')).toBe(true)
    expect(optionMatchesSearch(CODED, 'pxa')).toBe(true)
    expect(optionMatchesSearch(CODED, 'sport')).toBe(false)
    expect(optionMatchesSearch({ ...CODED, manufacturerCode: null }, 'pxa')).toBe(false)
  })
})

// KAN-598 (Anto, 2026-11-11, option A): a detail the provider refused (400/422)
// is said, never shown as a clean empty load — and the class name stays out.
describe('OptionsTab — a refused request (KAN-598)', () => {
  it('says auto-i-dat refused the request instead of «no options»', () => {
    renderTab({ spec: buildSpec({ options: [], details: { ...detailsPresent, options: { state: 'present', loadedAt: '2026-11-08T10:00:00Z', note: 'ProviderRequestError' } } }) })
    const notice = screen.getByTestId('detail-state-options')
    expect(notice).toHaveTextContent(i18n.t('configurator.details.notes.providerRequestRefused'))
    expect(notice).not.toHaveTextContent('ProviderRequestError')
    expect(screen.queryByText(i18n.t('configurator.options.empty'))).not.toBeInTheDocument()
  })

  it('names an option in the UI language as delivered and finds it by any of its names (KAN-595)', async () => {
    const user = userEvent.setup()
    const PUMP: CatalogueOptionRead = {
      ...SPORT,
      id: 'opt-pump',
      optionCode: 'HP1',
      description: 'Wärmepumpe',
      descriptions: { de: 'Wärmepumpe', fr: 'Pompe à chaleur', it: 'Pompa di calore', en: null },
    }
    await i18n.changeLanguage('fr')
    try {
      renderTab({ spec: buildSpec({ options: [PUMP, FOG] }) })
      expect(screen.getByText('Pompe à chaleur')).toBeInTheDocument()
      expect(screen.queryByText('Wärmepumpe')).not.toBeInTheDocument()
      expect(screen.getByText('Fog lights')).toBeInTheDocument() // no texts sent: the delivered one
      await user.type(screen.getByTestId('options-search'), 'wärme')
      expect(screen.getByText('Pompe à chaleur')).toBeInTheDocument()
      expect(screen.queryByText('Fog lights')).not.toBeInTheDocument()
    } finally {
      await i18n.changeLanguage('de')
    }
    expect(optionMatchesSearch(PUMP, 'calore')).toBe(true)
  })
})

// KAN-978 (Anto, 2026-12-04, «warn only on the seller's own picks»): the
// conflict warning names a pair only when the seller ticked at least one end
// and the other is chosen; never two standard items, never a pack and its
// own content.
describe('OptionsTab — conflict warning only on the seller’s own picks (KAN-978)', () => {
  const INCLUDED2: CatalogueOptionRead = { ...INCLUDED, id: 'opt-radio', optionCode: 'RADIO', description: 'Radio', equipmentFeatures: [] }
  const excludes = (from: CatalogueOptionRead, to: CatalogueOptionRead): CatalogueOptionRelationRead => ({
    fromOptionId: from.id,
    toOptionId: to.id,
    toOptionCode: to.optionCode,
    toOptionDescription: to.description,
    relationType: 'excludes',
    priceInCombination: null,
  })
  const contains = (from: CatalogueOptionRead, to: CatalogueOptionRead): CatalogueOptionRelationRead => ({
    ...excludes(from, to),
    relationType: 'contains',
  })

  it('two included options that exclude each other raise no warning', () => {
    renderTab({ spec: buildSpec({ options: [INCLUDED, INCLUDED2], optionRelations: [excludes(INCLUDED, INCLUDED2)] }) })
    expect(screen.queryByTestId('options-conflict-warning')).not.toBeInTheDocument()
  })

  it('two included options with draft entries (a reopened configuration, corrected features) raise no warning', () => {
    // A saved configuration stores every included option with `selected: true`
    // and reopening puts it in the draft; correcting an included option's
    // features does the same. Neither is the seller ticking it.
    renderTab({
      spec: buildSpec({ options: [INCLUDED, INCLUDED2], optionRelations: [excludes(INCLUDED, INCLUDED2)] }),
      selected: new Map([
        [INCLUDED.id, toInput(INCLUDED)],
        [INCLUDED2.id, toInput(INCLUDED2)],
      ]),
    })
    expect(screen.queryByTestId('options-conflict-warning')).not.toBeInTheDocument()
  })

  it('a ticked pack that «excludes» its own content raises no warning, whichever way the two rows run', () => {
    const packIncludedChild = { ...CHILD, isIncluded: true }
    renderTab({
      spec: buildSpec({
        options: [PACK, packIncludedChild, CHILD2, PACK2, OUTER, DEEP],
        optionRelations: [
          // contains pack → content, excludes pack → content
          contains(PACK, packIncludedChild),
          excludes(PACK, packIncludedChild),
          // contains pack → content, excludes content → pack
          contains(PACK2, CHILD2),
          excludes(CHILD2, PACK2),
          // the contains row stored content → pack
          contains(DEEP, OUTER),
          excludes(OUTER, DEEP),
        ],
      }),
      selected: new Map([
        [PACK.id, toInput(PACK)],
        [PACK2.id, toInput(PACK2)],
        [CHILD2.id, toInput(CHILD2)],
        [OUTER.id, toInput(OUTER)],
        [DEEP.id, toInput(DEEP)],
      ]),
    })
    expect(screen.queryByTestId('options-conflict-warning')).not.toBeInTheDocument()
  })

  it('a ticked option excluding an included one warns', () => {
    renderTab({
      spec: buildSpec({ options: [SPORT, INCLUDED], optionRelations: [excludes(SPORT, INCLUDED)] }),
      selected: new Map([[SPORT.id, toInput(SPORT)]]),
    })
    const warning = screen.getByTestId('options-conflict-warning')
    expect(within(warning).getByText(/Sport seats · Air conditioning/)).toBeInTheDocument()
  })

  it('an included option excluding a ticked one warns too (the relation’s direction does not matter)', () => {
    renderTab({
      spec: buildSpec({ options: [SPORT, INCLUDED], optionRelations: [excludes(INCLUDED, SPORT)] }),
      selected: new Map([[SPORT.id, toInput(SPORT)]]),
    })
    expect(screen.getByTestId('options-conflict-warning')).toBeInTheDocument()
  })

  it('a ticked option excluding a ticked one warns', () => {
    renderTab({
      spec: buildSpec({ options: [SPORT, FOG], optionRelations: [excludes(SPORT, FOG)] }),
      selected: new Map([
        [SPORT.id, toInput(SPORT)],
        [FOG.id, toInput(FOG)],
      ]),
    })
    const warning = screen.getByTestId('options-conflict-warning')
    expect(within(warning).getByText(/Sport seats · Fog lights/)).toBeInTheDocument()
  })

  it('an unticked option excluding an included one does not warn', () => {
    renderTab({ spec: buildSpec({ options: [SPORT, INCLUDED], optionRelations: [excludes(SPORT, INCLUDED)] }) })
    expect(screen.queryByTestId('options-conflict-warning')).not.toBeInTheDocument()
  })
})

// KAN-979 (Anto, 2026-12-04, «only what matters now»): a relation line is
// shown only when its other end is chosen, worded for that state, once.
describe('OptionsTab — relation lines only for the current selection (KAN-979)', () => {
  const rel = (
    from: CatalogueOptionRead,
    to: CatalogueOptionRead,
    relationType: string,
  ): CatalogueOptionRelationRead => ({
    fromOptionId: from.id,
    toOptionId: to.id,
    toOptionCode: to.optionCode,
    toOptionDescription: to.description,
    relationType,
    priceInCombination: null,
  })
  const relationText = (key: string, option: string) => i18n.t(`configurator.options.relations.${key}`, { option })
  // As staging stores them (2026-12-04): auto-i lists an exclusion on both
  // options, so every `excludes` row has its reverse.
  const bothWays = (a: CatalogueOptionRead, b: CatalogueOptionRead) => [rel(a, b, 'excludes'), rel(b, a, 'excludes')]

  it('shows no relation line while nothing is chosen', () => {
    renderTab({
      spec: buildSpec({
        options: [PACK, CHILD, SPORT, FOG],
        optionRelations: [rel(PACK, CHILD, 'contains'), ...bothWays(SPORT, FOG), ...bothWays(PACK, SPORT)],
      }),
    })
    expect(screen.queryAllByTestId('option-relation-line')).toHaveLength(0)
  })

  it('a chosen pack: each of its contents says «schon in Pack X enthalten» once, and nothing else', () => {
    renderTab({
      spec: buildSpec({
        options: [PACK, CHILD, CHILD2, SPORT],
        optionRelations: [
          rel(PACK, CHILD, 'contains'),
          rel(PACK, CHILD2, 'contains'),
          // auto-i's «the pack replaces the single item», both ways
          ...bothWays(PACK, CHILD),
          ...bothWays(SPORT, CHILD2),
        ],
      }),
      selected: new Map([[PACK.id, toInput(PACK)]]),
    })
    const inPack = relationText('inChosenPackage', 'Winter package')
    expect(within(screen.getByTestId('option-row-opt-child')).getAllByText(inPack)).toHaveLength(1)
    expect(within(screen.getByTestId('option-row-opt-child2')).getAllByText(inPack)).toHaveLength(1)
    // a pack and its own content never read as excluding each other
    expect(screen.queryByText(relationText('excludes', 'Winter package'))).not.toBeInTheDocument()
    expect(screen.queryByText(relationText('excludes', 'Heated seats'))).not.toBeInTheDocument()
    // Sport seats excludes Park assist, which is not chosen: no line on either
    expect(within(screen.getByTestId('option-row-opt-sport')).queryAllByTestId('option-relation-line')).toHaveLength(0)
    // exactly the two «schon in» lines on the whole tab
    expect(screen.getAllByTestId('option-relation-line')).toHaveLength(2)
  })

  it('an option that excludes a chosen one says so once, though the exclusion is stored both ways', () => {
    renderTab({
      spec: buildSpec({ options: [SPORT, FOG], optionRelations: bothWays(SPORT, FOG) }),
      selected: new Map([[FOG.id, toInput(FOG)]]),
    })
    expect(within(screen.getByTestId('option-row-opt-sport')).getAllByText(relationText('excludes', 'Fog lights'))).toHaveLength(1)
    // Fog lights' own row: Sport seats is not chosen, so nothing
    expect(within(screen.getByTestId('option-row-opt-fog')).queryAllByTestId('option-relation-line')).toHaveLength(0)
    expect(screen.getAllByTestId('option-relation-line')).toHaveLength(1)
  })

  it('two standard items that exclude each other show no line', () => {
    const RADIO: CatalogueOptionRead = { ...INCLUDED, id: 'opt-radio', optionCode: 'RADIO', description: 'Radio', equipmentFeatures: [] }
    renderTab({ spec: buildSpec({ options: [INCLUDED, RADIO], optionRelations: bothWays(INCLUDED, RADIO) }) })
    expect(screen.queryAllByTestId('option-relation-line')).toHaveLength(0)
  })

  it('two standard items with draft entries (a reopened configuration, corrected features) still show no line', () => {
    const RADIO: CatalogueOptionRead = { ...INCLUDED, id: 'opt-radio', optionCode: 'RADIO', description: 'Radio', equipmentFeatures: [] }
    renderTab({
      spec: buildSpec({ options: [INCLUDED, RADIO], optionRelations: bothWays(INCLUDED, RADIO) }),
      selected: new Map([[INCLUDED.id, toInput(INCLUDED)], [RADIO.id, toInput(RADIO)]]),
    })
    expect(screen.queryAllByTestId('option-relation-line')).toHaveLength(0)
  })

  it('names the other option in the UI language, whichever way the row runs', () => {
    const FOG_TEXTS = { ...FOG, descriptions: { de: 'Nebelscheinwerfer', fr: null, it: null, en: 'Fog lights' } }
    const { rerenderWith } = renderTab({
      spec: buildSpec({ options: [SPORT, FOG_TEXTS], optionRelations: [rel(SPORT, FOG_TEXTS, 'excludes')] }),
      selected: new Map([[FOG.id, toInput(FOG)]]),
    })
    // stored on this row's option (outgoing)
    expect(within(screen.getByTestId('option-row-opt-sport')).getByText(relationText('excludes', 'Nebelscheinwerfer'))).toBeInTheDocument()
    // stored on the other option, read from its target's row (incoming)
    rerenderWith({ spec: buildSpec({ options: [SPORT, FOG_TEXTS], optionRelations: [rel(FOG_TEXTS, SPORT, 'excludes')] }) })
    expect(within(screen.getByTestId('option-row-opt-sport')).getByText(relationText('excludes', 'Nebelscheinwerfer'))).toBeInTheDocument()
  })

  it('a standard item counts as chosen: an option it excludes says so, though nothing is ticked', () => {
    renderTab({ spec: buildSpec({ options: [INCLUDED, SPORT], optionRelations: bothWays(INCLUDED, SPORT) }) })
    expect(
      within(screen.getByTestId('option-row-opt-sport')).getAllByText(relationText('excludes', 'Air conditioning')),
    ).toHaveLength(1)
    // the standard item's own row: Sport seats is not chosen, so nothing
    expect(within(screen.getByTestId('option-row-opt-ac')).queryAllByTestId('option-relation-line')).toHaveLength(0)
  })

  it('a pack names a ticked content as «Enthält X», under the pack only', () => {
    renderTab({
      spec: buildSpec({ options: [PACK, CHILD], optionRelations: [rel(PACK, CHILD, 'contains')] }),
      selected: new Map([[CHILD.id, toInput(CHILD)]]),
    })
    expect(
      within(screen.getByTestId('option-row-opt-pack')).getAllByText(relationText('contains', 'Heated seats')),
    ).toHaveLength(1)
    // the content is ticked, the pack is not: no «schon in» line under it
    expect(within(screen.getByTestId('option-row-opt-child')).queryAllByTestId('option-relation-line')).toHaveLength(0)
  })
})

// KAN-983 (Anto, 2026-12-15, option 1): a directed relation reads from the
// source's side on the source's row and names the source as the subject on
// its target's row — the target never reads the source's price as its own.
describe('OptionsTab — a directed relation reads right on both rows (KAN-983)', () => {
  // Sport seats (A) is the source, Fog lights (B) the target; both chosen, so
  // each row shows its line (KAN-979).
  const directed = (relationType: string, priceInCombination: string | null = null): CatalogueOptionRelationRead => ({
    fromOptionId: SPORT.id,
    toOptionId: FOG.id,
    toOptionCode: FOG.optionCode,
    toOptionDescription: FOG.description,
    relationType,
    priceInCombination,
  })
  const bothChosen = new Map([[SPORT.id, toInput(SPORT)], [FOG.id, toInput(FOG)]])
  const lineTexts = (row: string) =>
    within(screen.getByTestId(row)).queryAllByTestId('option-relation-line').map((el) => el.textContent)
  const text = (key: string, option: string, price = '') => i18n.t(`configurator.options.relations.${key}`, { option, price })

  it.each([
    ['price_in_combination_with', 'priceInCombinationWith', '400.00'],
    ['becomes_standard_with', 'becomesStandardWith', null],
    ['only_with', 'onlyWith', null],
    ['only_in_combination_with', 'onlyInCombinationWith', null],
  ])('%s: the source names the target as today, the target names the source as the subject', (type, key, price) => {
    renderTab({ spec: buildSpec({ options: [SPORT, FOG], optionRelations: [directed(type, price)] }), selected: bothChosen })
    const chf = price != null ? formatCurrencyChf(Number(price)) : ''

    expect(lineTexts('option-row-opt-sport')).toEqual([text(key, 'Fog lights', chf)])
    expect(lineTexts('option-row-opt-fog')).toEqual([text(`${key}OnTarget`, 'Sport seats', chf)])
    // the source's own wording never appears under the target
    expect(lineTexts('option-row-opt-fog')).not.toContain(text(key, 'Sport seats', chf))
  })

  it('the price on the target\'s row is the source\'s: «Sport seats kostet mit dieser Option CHF 400.00»', () => {
    renderTab({
      spec: buildSpec({ options: [SPORT, FOG], optionRelations: [directed('price_in_combination_with', '400.00')] }),
      selected: bothChosen,
    })
    const [line] = lineTexts('option-row-opt-fog')
    expect(line?.startsWith('Sport seats')).toBe(true)
    expect(line).toContain(formatCurrencyChf(400))
  })

  it.each(['fr', 'it', 'en'])('the target\'s wording exists in %s and differs from the source\'s', async (lng) => {
    await i18n.loadLanguages(lng)
    const fixed = i18n.getFixedT(lng)
    for (const key of ['priceInCombinationWith', 'becomesStandardWith', 'onlyWith', 'onlyInCombinationWith']) {
      const onTarget = fixed(`configurator.options.relations.${key}OnTarget`, { option: 'A', price: 'CHF 1.00' })
      expect(onTarget.startsWith('A')).toBe(true)
      expect(onTarget).not.toBe(fixed(`configurator.options.relations.${key}`, { option: 'A', price: 'CHF 1.00' }))
    }
  })

  it('a relation that holds both ways keeps its one wording on the target\'s row', () => {
    renderTab({
      spec: buildSpec({ options: [SPORT, FOG], optionRelations: [directed('not_in_combination_with')] }),
      selected: bothChosen,
    })
    expect(lineTexts('option-row-opt-fog')).toEqual([text('notInCombinationWith', 'Sport seats')])
  })
})

describe('OptionsTab — groups in the list order, «Pakete» first (KAN-980)', () => {
  const opt = (id: string, optionGroup: string | null): CatalogueOptionRead => ({
    ...SPORT,
    id,
    optionCode: id.toUpperCase(),
    description: id,
    optionGroup,
  })

  it('renders the groups in the option_group list order, a code the list lacks after them, ungrouped last', () => {
    renderTab({
      spec: buildSpec({
        // the provider's order, deliberately not the list's
        options: [opt('a', 'comfort'), opt('b', null), opt('c', 'packages'), opt('d', 'retired_group'), opt('e', 'comfort')],
      }),
      optionGroupOrder: ['packages', 'safety', 'comfort'],
    })
    const rows = screen.getAllByTestId(/^option-row-/).map((row) => row.dataset.testid)
    expect(rows).toEqual(['option-row-c', 'option-row-a', 'option-row-e', 'option-row-d', 'option-row-b'])
  })

  it('sorts the groups by code while the list order is unknown (list not loaded)', () => {
    // the provider's order puts packages first; without the list, by code
    renderTab({ spec: buildSpec({ options: [opt('c', 'packages'), opt('a', 'comfort')] }) })
    const rows = screen.getAllByTestId(/^option-row-/).map((row) => row.dataset.testid)
    // no order known: by code, a stable order
    expect(rows).toEqual(['option-row-a', 'option-row-c'])
  })
})
