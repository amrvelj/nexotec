import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Alert, Chip, Group, Select, Stack, Switch } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { CircleAlert, Copy, Database, Plug, ShieldOff, Unplug } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { formatCurrencyChf, formatNumber } from '../../../../utils/format'
import {
  ActionBar,
  ColumnConfigPanel,
  type ColumnRegistryEntry,
  DataGrid,
  defaultColumnLayout,
  type FilterPredicate,
  type GridColumnDef,
  offeredPredicates,
  OverviewShellRegion,
  type SavedView,
  SelectionBar,
  type SortSpec,
  sortSpecFromQueryParam,
  sortSpecToQueryParam,
  ViewsAndFilters,
} from '@nexotec/ui-kit'
import { useUiPreferencesContext } from '../../../../hooks/UiPreferencesContext'
import { useGridPreferences } from '../../../../hooks/useGridPreferences'
import { useColumnPanelLabels } from '../../../../hooks/useColumnPanelLabels'
import { useViewsAndFiltersLabels } from '../../../../hooks/useViewsAndFiltersLabels'
import { useSavedViews } from '../../../../hooks/useSavedViews'
import { api } from '../../../../api/client'
import {
  applyCatalogueFilters,
  buildCatalogueFilterFields,
  CATALOGUE_LABEL_LISTS,
  catalogueFilterScope,
  readLegacyCataloguePredicates,
} from '../../catalogueOptions'
import { fetchAllReferenceValues, LABEL_FIELD, resolveLanguage } from '../../../../hooks/useReferenceValueOptions'
import type {
  CatalogueBrandPage,
  CatalogueBrowseMode,
  CatalogueBrowseOperation,
  CatalogueBrowseState,
  CatalogueFacetsRead,
  CatalogueModelGroupPage,
  CatalogueVariantPage,
  CatalogueVariantRead,
  GridSchemaRead,
  ReferenceValueRead,
} from '../../../../api/types'
import { useActionBarLabels } from '../../../../hooks/useActionBarLabels'
import { useDataGridLabels } from '../../../../hooks/useDataGridLabels'
import { vehicleLabel } from '../../vehicleLabels'
import { UnmappedCodeValue } from '../UnmappedCodeValue'
import { useSearchParamsPatch } from '../../../../shared/useSearchParamsPatch'
import { sortableFieldsOf } from '../../../../shared/gridSchema'
import { parseFiltersParam } from '../../../../shared/filtersParam'

const GRID_KEY = 'mdm.catalogue.variants'
// The server's default order (model, then version — KAN-892); a column sorts server-side.
const DEFAULT_SORT: SortSpec[] = []
const DEFAULT_VEHICLE_KIND = 'passenger_car'
// Answers are kept for the session's work on a brand: no refetch on window
// focus and none while fresh. The server reads the shared catalogue cache
// (KAN-892), asking the provider only for an absent or stale brand tree.
const PROVIDER_QUERY = { staleTime: 5 * 60 * 1000, refetchOnWindowFocus: false } as const


/** Every faceted reference list, fetched once and merged into a
 * `(listCode, valueCode) -> label` lookup in the current UI language.
 *
 * KAN-239 — each list is paged within the API's cap (it once asked
 * `limit=200`, which the API answers 422) and retired values are included,
 * because a variant can still carry one. A list that failed to load is
 * `null`: its codes render as `⚠ <code>` and `labelsFailed` drives an alert.
 * A code missing from its list, or with no label in this language, renders
 * `⚠ <code>` too — never the raw code as if it were a label. */
function useReferenceLabels(): {
  labelFor: (listCode: string, valueCode: string) => string
  activeValuesOf: (listCode: string) => string[]
  labelsLoaded: boolean
  labelsFailed: boolean
} {
  const { i18n } = useTranslation()
  const field = LABEL_FIELD[resolveLanguage(i18n.language)]
  const listCodes = useMemo(() => CATALOGUE_LABEL_LISTS, [])

  const results = useQuery({
    queryKey: ['catalogue-facet-labels', listCodes],
    queryFn: async (): Promise<Record<string, ReferenceValueRead[] | null>> => {
      const lists = await Promise.all(
        listCodes.map((code) =>
          fetchAllReferenceValues(code)
            .then((rows) => [code, rows] as const)
            .catch(() => [code, null] as const),
        ),
      )
      return Object.fromEntries(lists)
    },
  })

  const labelFor = useCallback(
    (listCode: string, valueCode: string): string => {
      // Still loading: the code stands in until the labels arrive.
      if (!results.data) return valueCode
      const label = results.data[listCode]?.find((v) => v.valueCode === valueCode)?.[field]
      return typeof label === 'string' && label.trim() !== '' ? label : `⚠ ${valueCode}`
    },
    [results.data, field],
  )

  const activeValuesOf = useCallback(
    (listCode: string): string[] =>
      (results.data?.[listCode] ?? []).filter((v) => v.active).map((v) => v.valueCode),
    [results.data],
  )

  return {
    labelFor,
    activeValuesOf,
    labelsLoaded: results.data !== undefined,
    labelsFailed: results.data ? Object.values(results.data).some((rows) => rows === null) : false,
  }
}

export interface CatalogueBrowseGridProps {
  mode: CatalogueBrowseMode
  /** When set, a row activates (click / Enter) instead of just selecting —
   * the configurator overlay's "Find the car" phase (C-C) passes this to
   * pick a variant. Unset on the standalone `/catalogue` page: selection
   * only, no row navigation (a variant detail screen is C-E). */
  onSelectVariant?: (variant: CatalogueVariantRead) => void
}

/** What this grid applies of stored predicates (a link, a saved view): the
 * legacy «grösser/kleiner als» read as the inclusive bounds they were always
 * sent as, then narrowed to the catalogue's filter scope (ADR-102). The views
 * control asks the same function whether a view was narrowed (KAN-475) — the
 * facet-based builder fields are not the scope, and would mark a fully
 * applied view as changed while the facets load. */
function narrowCataloguePredicates(stored: FilterPredicate[], schema: GridSchemaRead | undefined): FilterPredicate[] {
  return offeredPredicates(readLegacyCataloguePredicates(stored), catalogueFilterScope(schema))
}

// KAN-767: the catalogue query a `notInContract` answer refused, in the UI language.
const REFUSED_OPERATION_KEYS: Record<CatalogueBrowseOperation, string> = {
  brands: 'catalogueBrowse.notInContract.operation.brands',
  modelGroups: 'catalogueBrowse.notInContract.operation.modelGroups',
  variants: 'catalogueBrowse.notInContract.operation.variants',
  facetValues: 'catalogueBrowse.notInContract.operation.facetValues',
  catalogueTree: 'catalogueBrowse.notInContract.operation.catalogueTree',
}

/**
 * The catalogue results grid — the drill-down (vehicle kind → brand →
 * model group), the provider's facets, saved views, column config,
 * selection. **Live on the identAPI** (ADR-112, KAN-548): the brands, the
 * model groups, each facet field and each page of variants are one provider
 * request each, made only once the user has chosen enough — a brand at least
 * — so nothing is fetched for a page nobody asked for. The provider's states
 * (`notConfigured`, `notInContract`, `unavailable`) are alerts, never a
 * broken grid. Standalone on `/catalogue`, and embedded in the configurator
 * overlay's "Find the car" phase (C-C).
 */
// The «Alle» chip's value: no generation key is this (keys are digits or `m-…`).
const ALL_GENERATIONS = '*'

/** The tree's figures that became columns with the registry (KAN-461 PR-4d, ADR-060). */
const SPEC_FIGURES = ['gears', 'cylinders', 'totalKw', 'totalPs', 'weightEmptyKg', 'weightTotalKg'] as const

export function CatalogueBrowseGrid({ mode, onSelectVariant }: CatalogueBrowseGridProps) {
  const { t } = useTranslation()
  const dataGridLabels = useDataGridLabels()
  const { density, setDensity } = useUiPreferencesContext()
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: DEFAULT_SORT })
  const savedViews = useSavedViews(GRID_KEY)
  // KAN-1107: every URL write patches the params; several in one handler compose.
  const [searchParams, updateUrl] = useSearchParamsPatch()
  const { labelFor, activeValuesOf, labelsLoaded, labelsFailed } = useReferenceLabels()

  const vehicleKind = searchParams.get('kind') || DEFAULT_VEHICLE_KIND
  const brand = searchParams.get('brand') || null
  // KAN-981 (Anto, 2026-12-04): model → generation → filters. `model` is the
  // model's name (every generation of it, the «Alle» chip); `modelGroup` is
  // one generation's key, chosen among that model's chips.
  const modelParam = searchParams.get('model') || null
  const modelGroupKey = searchParams.get('modelGroup') || null
  // KAN-932 (PRD NurNeue; Anto, 2026-12-03, option A): «Nur aktuelle Modelle»,
  // on by default in «Neuwagen» and off in «Gebrauchtwagen». The URL holds
  // only a choice that differs from the mode's default (`current=1|0`).
  const currentParam = searchParams.get('current')
  const currentOnly = currentParam === '1' ? true : currentParam === '0' ? false : mode === 'build'
  // KAN-461 PR-4d: the served registry says which columns sort, the filter fields and the
  // default columns (`GET /v1/catalogue/variants/grid-schema`). The page waits for it, so a
  // link's sort or filter is neither dropped nor sent unchecked meanwhile.
  const { data: gridSchema, isError: schemaFailed, refetch: refetchSchema } = useQuery({
    queryKey: ['grid-schema', 'catalogue-variants'],
    queryFn: () => api.get<GridSchemaRead>('/catalogue/variants/grid-schema'),
    staleTime: Infinity,
  })
  const sortableFields = useMemo(() => sortableFieldsOf(gridSchema), [gridSchema])
  // A stored sort on a field the registry does not sort (the trim, the CO₂ — not in the
  // stored tree) is narrowed away like an unoffered predicate (ADR-102), never sent as a 422.
  const sort = (searchParams.get('sort') ? sortSpecFromQueryParam(searchParams.get('sort')) : gridPrefs.sort).filter((s) => sortableFields.has(s.field))
  // KAN-458: a predicate from the URL or a saved view that this grid does
  // not offer is neither sent nor shown as an active filter.
  const narrowPredicates = useCallback((stored: FilterPredicate[]) => narrowCataloguePredicates(stored, gridSchema), [gridSchema])
  const predicates = narrowPredicates(parseFiltersParam(searchParams.get('filters')))


  const setSort = (next: SortSpec[]) => {
    gridPrefs.setSort(next)
    updateUrl({ sort: sortSpecToQueryParam(next) ?? null })
  }
  const setPredicates = (next: FilterPredicate[]) => {
    updateUrl({ filters: next.length > 0 ? JSON.stringify(next) : null })
  }

  const [query, setQuery] = useState(() => searchParams.get('q') ?? '')
  const [debouncedQuery] = useDebouncedValue(query, 250)
  useEffect(() => {
    updateUrl({ q: debouncedQuery || null })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debouncedQuery])

  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set())

  // Every provider query carries the drill-down scope; a brand (or a model
  // group) is the least the provider is asked with (ADR-112 (4)).
  const scopeParams = (extra: Record<string, string | null | undefined> = {}) => {
    const params = new URLSearchParams({ vehicleKind })
    if (brand) params.set('brand', brand)
    if (modelGroupKey) params.set('modelGroupKey', modelGroupKey)
    for (const [key, value] of Object.entries(extra)) if (value) params.set(key, value)
    return params
  }
  const scoped = brand !== null || modelGroupKey !== null
  const setCurrentOnly = (next: boolean) => updateUrl({ current: next === (mode === 'build') ? null : next ? '1' : '0' })
  // A mode switch brings the toggle back to that mode's default.
  const previousMode = useRef(mode)
  useEffect(() => {
    if (previousMode.current !== mode) {
      previousMode.current = mode
      updateUrl({ current: null })
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode])
  const currentOnlyParam = currentOnly ? 'true' : 'false'

  const brandsQuery = useQuery({
    queryKey: ['catalogue-brands', vehicleKind],
    queryFn: () => api.get<CatalogueBrandPage>(`/catalogue/brands?vehicleKind=${encodeURIComponent(vehicleKind)}`),
    ...PROVIDER_QUERY,
  })
  // «Nur aktuelle Modelle» (PRD NurNeue) narrows the model groups, the variant
  // page and the facets alike (KAN-917); it is always sent, so the server never
  // guesses it from the mode (KAN-932).
  const modelGroupsQuery = useQuery({
    queryKey: ['catalogue-model-groups', vehicleKind, brand, mode, currentOnly],
    queryFn: () =>
      api.get<CatalogueModelGroupPage>(`/catalogue/model-groups?${scopeParams({ mode, currentOnly: currentOnlyParam }).toString()}`),
    enabled: brand !== null,
    ...PROVIDER_QUERY,
  })
  // KAN-917: a model group the toggle does not offer (one no longer built, after
  // turning «Nur aktuelle Modelle» on, or from an old link) is let go, never kept as a
  // scope the picker cannot show.
  const offeredGroups = modelGroupsQuery.data?.state === 'ok' ? modelGroupsQuery.data.items : null
  useEffect(() => {
    if (offeredGroups === null) return
    const patch: Record<string, string | null> = {}
    if (modelGroupKey !== null && !offeredGroups.some((g) => g.key === modelGroupKey)) patch.modelGroup = null
    if (modelParam !== null && !offeredGroups.some((g) => g.model === modelParam)) patch.model = null
    if (Object.keys(patch).length > 0) updateUrl(patch)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [modelGroupKey, modelParam, offeredGroups])
  // KAN-981: the model a generation belongs to — an old link may name the
  // generation alone; the field and the chips then show its model. Only the
  // model the URL names is sent: a generation's key already scopes the page,
  // so filling its model in costs no second request.
  const model = modelParam ?? offeredGroups?.find((g) => g.key === modelGroupKey)?.model ?? null
  const scopeModel = brand ? modelParam : null
  // One request per facet field, only once a brand is chosen **and the user
  // opened the views-and-filters control in this scope** (ADR-112 (4)): a
  // scope change — kind, brand, model group — costs its page and its model
  // groups, never four facet requests nobody looked at; the facets come when
  // the control is clicked open again.
  const facetsScope = `${vehicleKind}|${brand ?? ''}|${scopeModel ?? ''}|${modelGroupKey ?? ''}`
  const [facetsOpenedFor, setFacetsOpenedFor] = useState<string | null>(null)
  // The memory is cleared the moment the scope changes — during this very
  // render (React's derived-state pattern), so the query never sees "opened"
  // for a scope the user has not clicked the control in. Coming back to a
  // scope opened earlier costs nothing until the next click, even once the
  // cached facets have gone stale.
  if (facetsOpenedFor !== null && facetsOpenedFor !== facetsScope) {
    setFacetsOpenedFor(null)
  }
  const facetsQuery = useQuery({
    queryKey: ['catalogue-facets', vehicleKind, brand, scopeModel, modelGroupKey, mode, currentOnly],
    queryFn: () =>
      api.get<CatalogueFacetsRead>(`/catalogue/facets?${scopeParams({ mode, currentOnly: currentOnlyParam, model: scopeModel }).toString()}`),
    enabled: brand !== null && facetsOpenedFor === facetsScope,
    ...PROVIDER_QUERY,
  })

  const filterFields = useMemo(
    () => buildCatalogueFilterFields(t, gridSchema, facetsQuery.data, labelFor),
    [t, gridSchema, facetsQuery.data, labelFor],
  )

  const sortParam = sortSpecToQueryParam(sort)
  const variantsQuery = useInfiniteQuery({
    queryKey: ['catalogue-variants', vehicleKind, brand, scopeModel, modelGroupKey, mode, currentOnly, debouncedQuery, sortParam, predicates],
    queryFn: async ({ pageParam }: { pageParam: string | null }) => {
      // KAN-917, KAN-932: the toggle narrows the page too — on, only versions still produced.
      // KAN-981: a model scopes the page to every generation of it, a chip to one.
      const params = scopeParams({ mode, currentOnly: currentOnlyParam, model: scopeModel, q: debouncedQuery, sort: sortParam })
      applyCatalogueFilters(params, predicates, filterFields)
      // `cursor` is the provider page number: the page the user moved the grid to.
      if (pageParam) params.set('cursor', pageParam)
      return api.get<CatalogueVariantPage>(`/catalogue/variants?${params.toString()}`)
    },
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.nextCursor,
    enabled: scoped && gridSchema !== undefined,
    ...PROVIDER_QUERY,
  })

  // The next provider page is fetched only after the user has moved in the
  // grid (a wheel, a scroll, a key) since the last page arrived: the identAPI
  // pages at 10, so the grid's "within 10 rows of the end" prefetch (FR-UI-04)
  // would otherwise walk page after page with no scroll at all — the pages
  // nobody asked for that ADR-112 (4) forbids.
  const [scrolledSinceLastPage, setScrolledSinceLastPage] = useState(false)
  const armNextPage = () => setScrolledSinceLastPage(true)
  const loadNextPage = () => {
    setScrolledSinceLastPage(false)
    void variantsQuery.fetchNextPage()
  }
  // A movement counts for the query it happened in: a new brand, model group,
  // filter, sort or search, and every page that arrives, start from "not moved".
  const variantsKey = JSON.stringify([vehicleKind, brand, scopeModel, modelGroupKey, mode, currentOnly, debouncedQuery, sortParam, predicates])
  const loadedPages = variantsQuery.data?.pages.length ?? 0
  useEffect(() => {
    setScrolledSinceLastPage(false)
  }, [variantsKey, loadedPages])

  const firstPage = variantsQuery.data?.pages[0]
  // The provider's state, from whichever query answered first: the brand
  // list speaks for a Betrieb without access before any variant was asked.
  const state: CatalogueBrowseState | null = firstPage?.state ?? brandsQuery.data?.state ?? null
  // KAN-767: which query was refused, from the same answer as the state.
  const refusal = (firstPage ? firstPage.refusal : brandsQuery.data?.refusal) ?? null
  const browseAvailable = state === null || state === 'ok'
  // KAN-768: when the provider was not asked, refused or could not be reached, the state
  // alert above the grid explains why; the empty grid only defers to it. «Der Anbieter
  // führt keine Variante» (or «Keine Variante entspricht diesen Filtern») would be false.
  const providerEmptyState = browseAvailable
    ? null
    : {
        icon: <Database size={24} />,
        title: t('catalogueBrowse.providerEmptyState.title'),
        description: t('catalogueBrowse.providerEmptyState.description'),
      }
  const rows = useMemo(
    () => variantsQuery.data?.pages.flatMap((p) => p.items) ?? [],
    [variantsQuery.data],
  )
  const total = firstPage?.total ?? null
  const totalIsEstimate = firstPage?.totalIsEstimate ?? false


  const columns: GridColumnDef<CatalogueVariantRead>[] = useMemo(
    () => [
      {
        id: 'variant',
        header: t('catalogueBrowse.columns.variant'),
        cell: ({ row }) => <span style={{ fontWeight: 600 }}>{row.original.variantName}</span>,
        meta: { pinned: 'left', locked: true },
      },
      {
        id: 'brand',
        header: t('catalogueBrowse.columns.brand'),
        cell: ({ row }) => row.original.brandDisplayName,
      },
      {
        id: 'modelGroup',
        header: t('catalogueBrowse.columns.modelGroup'),
        cell: ({ row }) => row.original.modelGroupName,
      },
      {
        id: 'trim',
        header: t('catalogueBrowse.columns.trim'),
        cell: ({ row }) => row.original.spec.trimName ?? '—',
        // KAN-917: the brand tree carries no trim — «—» on every browsed row; it shows once a car is opened.
        meta: { defaultVisible: false },
      },
      {
        id: 'fuelType',
        header: t('catalogueBrowse.columns.fuelType'),
        cell: ({ row }) => codedCell(labelFor, 'fuel_type', row.original, 'fuelType'),
      },
      {
        id: 'bodyStyle',
        header: t('catalogueBrowse.columns.bodyStyle'),
        cell: ({ row }) => codedCell(labelFor, 'body_style', row.original, 'bodyStyle'),
      },
      {
        id: 'drivetrain',
        header: t('catalogueBrowse.columns.drivetrain'),
        cell: ({ row }) => codedCell(labelFor, 'drivetrain', row.original, 'drivetrain'),
        meta: { defaultVisible: false },
      },
      {
        id: 'transmission',
        header: t('catalogueBrowse.columns.transmission'),
        cell: ({ row }) => codedCell(labelFor, 'transmission', row.original, 'transmission'),
      },
      {
        id: 'ps',
        header: t('catalogueBrowse.columns.ps'),
        cell: ({ row }) => (row.original.spec.ps != null ? formatNumber(row.original.spec.ps) : '—'),
        meta: { align: 'right' },
      },
      {
        id: 'kw',
        header: t('catalogueBrowse.columns.kw'),
        cell: ({ row }) => (row.original.spec.kw != null ? formatNumber(row.original.spec.kw) : '—'),
        meta: { align: 'right', defaultVisible: false },
      },
      {
        id: 'displacementCcm',
        header: t('catalogueBrowse.columns.displacementCcm'),
        cell: ({ row }) =>
          row.original.spec.displacementCcm != null ? formatNumber(row.original.spec.displacementCcm) : '—',
        meta: { align: 'right', defaultVisible: false },
      },
      {
        id: 'basePrice',
        header: t('catalogueBrowse.columns.basePrice'),
        cell: ({ row }) =>
          row.original.currentPrice ? formatChf(row.original.currentPrice.amount) : '—',
        // KAN-917: the brand tree delivers no list price (the evidence is on KAN-917); a car opened shows its own.
        meta: { align: 'right', defaultVisible: false },
      },
      {
        id: 'productionFrom',
        header: t('catalogueBrowse.columns.productionFrom'),
        // KAN-917: a version without a production start has no year, never «0».
        cell: ({ row }) => row.original.modelYearFrom || '—', // KAN-931: null is an unknown start year (0 was, before)
        meta: { align: 'right' },
      },
      {
        id: 'productionTo',
        header: t('catalogueBrowse.columns.productionTo'),
        cell: ({ row }) => row.original.modelYearTo ?? t('catalogueBrowse.columns.inProduction'),
        meta: { align: 'right' },
      },
      {
        id: 'typeApprovals',
        header: t('catalogueBrowse.columns.typeApprovals'),
        cell: ({ row }) => row.original.typeApprovalNumbers.join(', ') || '—',
        meta: { defaultVisible: false, mono: true },
      },
      {
        id: 'doors',
        header: t('catalogueBrowse.columns.doors'),
        cell: ({ row }) => row.original.spec.doors ?? '—',
        // KAN-917: shown by default with body and gearbox — what tells two versions differing in doors alone apart.
        meta: { align: 'right' },
      },
      {
        id: 'seats',
        header: t('catalogueBrowse.columns.seats'),
        cell: ({ row }) => row.original.spec.seats ?? '—',
        meta: { align: 'right', defaultVisible: false },
      },
      {
        id: 'co2Gkm',
        header: t('catalogueBrowse.columns.co2Gkm'),
        cell: ({ row }) => row.original.spec.co2Gkm ?? '—',
        // Neither sorts nor filters (KAN-892): the brand tree carries no CO₂; a car's value shows once it is opened.
        meta: { align: 'right', defaultVisible: false },
      },
      // ADR-060 (KAN-461 PR-4d): every other figure the stored tree holds, one click away.
      ...SPEC_FIGURES.map(
        (field): GridColumnDef<CatalogueVariantRead> => ({
          id: field,
          header: t(`catalogueBrowse.columns.${field}`),
          cell: ({ row }) => (row.original.spec[field] != null ? formatNumber(row.original.spec[field]) : '—'),
          meta: { align: 'right', defaultVisible: false },
        }),
      ),
    ],
    [t, labelFor],
  )

  // The registry's default columns (the variant stays, locked); the cells are this grid's own.
  const servedColumns: GridColumnDef<CatalogueVariantRead>[] = useMemo(() => {
    const served = new Map((gridSchema?.fields ?? []).map((f) => [f.field, f]))
    return columns.map((c) => {
      const field = served.get(String(c.id))
      return { ...c, meta: { ...c.meta, defaultVisible: Boolean(c.meta?.locked) || (field?.defaultVisible ?? c.meta?.defaultVisible ?? true) } }
    })
  }, [columns, gridSchema])

  const columnRegistry: ColumnRegistryEntry[] = useMemo(
    () =>
      servedColumns.map((c) => ({
        id: String(c.id),
        label: typeof c.header === 'string' ? c.header : String(c.id),
        defaultVisible: c.meta?.defaultVisible ?? true,
        locked: c.meta?.locked,
      })),
    [servedColumns],
  )
  // A user with no saved layout sees the documented default subset, the
  // rest one click away (ADR-060): DataGrid without a layout would render
  // every column, defaultVisible ignored (KAN-361). Panel and grid read
  // this one value.
  const columnLayout = useMemo(
    () => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry),
    [gridPrefs.columnLayout, columnRegistry],
  )
  const columnPanelLabels = useColumnPanelLabels()
  const viewsAndFiltersLabels = useViewsAndFiltersLabels()
  const actionBarLabels = useActionBarLabels()

  const isFiltered = debouncedQuery.length > 0 || predicates.length > 0 || modelGroupKey !== null || model !== null
  const currentViewName =
    (appliedViewId && savedViews.views.find((v) => v.id === appliedViewId)?.name) ||
    t('catalogueBrowse.allVariantsView')

  const applyView = (view: SavedView) => {
    setAppliedViewId(view.id)
    if (view.snapshot.sort) setSort(view.snapshot.sort)
    if (view.snapshot.columnLayout) gridPrefs.setColumnLayout(view.snapshot.columnLayout)
    if (view.snapshot.filters) setPredicates(view.snapshot.filters)
  }

  // KAN-917: until the lists arrive the kind offers no option, so the field
  // stays empty rather than showing the raw key (`labelFor`'s stand-in); a
  // list that failed shows the kind as `⚠ <code>`, never as a label.
  const activeKinds = activeValuesOf('vehicle_kind').map((code) => ({ value: code, label: labelFor('vehicle_kind', code) }))
  const kindOptions =
    activeKinds.length > 0 ? activeKinds : labelsLoaded ? [{ value: vehicleKind, label: labelFor('vehicle_kind', vehicleKind) }] : []
  const brandOptions = (brandsQuery.data?.items ?? []).map((b) => ({ value: b.name, label: b.name }))
  // KAN-981: the list names each model once — a model in two generations is
  // two groups on the wire, one entry here; its generations are the chips.
  // The server's order is kept (first seen): it is ADR-190's collation, one
  // order for every language — re-sorting here could only disagree with it.
  const groupItems = modelGroupsQuery.data?.items ?? []
  const modelOptions = Array.from(new Set(groupItems.map((g) => g.model))).map((name) => ({ value: name, label: name }))
  const generations = model === null ? [] : groupItems.filter((g) => g.model === model)
  const generationLabel = (g: (typeof groupItems)[number]) =>
    g.productionYearFrom === null ? g.name : `${g.productionYearFrom}–${g.productionYearTo ?? ''}`

  const stateAlert =
    state === 'notConfigured' ? (
      <Alert icon={<Plug size={16} />} color="yellow" title={t('catalogueBrowse.notConfigured.title')} data-testid="catalogue-state-notConfigured">
        {t('catalogueBrowse.notConfigured.body')}
      </Alert>
    ) : state === 'notInContract' ? (
      <Alert
        icon={<ShieldOff size={16} />}
        color="yellow"
        // KAN-767 (Anto, 2026-11-19): only a licence option the probe
        // recorded as not granted proves a contract gap; any other refusal
        // (an older answer without `refusal` included) gets the neutral title.
        title={t(refusal?.licenceOption ? 'catalogueBrowse.notInContract.title' : 'catalogueBrowse.notInContract.refusedTitle')}
        data-testid="catalogue-state-notInContract"
      >
        {refusal === null
          ? t('catalogueBrowse.notInContract.body')
          : refusal.licenceOption
            ? t('catalogueBrowse.notInContract.bodyOption', {
                operation: t(REFUSED_OPERATION_KEYS[refusal.operation]),
                option: refusal.licenceOption,
              })
            : t('catalogueBrowse.notInContract.bodyRefused', { operation: t(REFUSED_OPERATION_KEYS[refusal.operation]) })}
      </Alert>
    ) : state === 'unavailable' ? (
      <Alert icon={<Unplug size={16} />} color="yellow" title={t('catalogueBrowse.unavailable.title')} data-testid="catalogue-state-unavailable">
        {t('catalogueBrowse.unavailable.body')}
      </Alert>
    ) : null

  return (
    <Stack gap="md">
      <Group gap="sm" wrap="wrap">
        <Select
          aria-label={t('catalogueBrowse.drilldown.vehicleKind')}
          data={kindOptions}
          value={vehicleKind}
          onChange={(value) => updateUrl({ kind: value && value !== DEFAULT_VEHICLE_KIND ? value : null, brand: null, model: null, modelGroup: null })}
          allowDeselect={false}
          w={200}
        />
        <Select
          aria-label={t('catalogueBrowse.drilldown.brand')}
          placeholder={t('catalogueBrowse.drilldown.brandPlaceholder')}
          data={brandOptions}
          value={brand}
          onChange={(value) => updateUrl({ brand: value, model: null, modelGroup: null })}
          error={brandsQuery.isError ? t('catalogueBrowse.drilldown.brandsLoadError') : undefined}
          clearable
          searchable
          w={220}
        />
        <Select
          aria-label={t('catalogueBrowse.drilldown.modelGroup')}
          placeholder={
            brand
              ? t('catalogueBrowse.drilldown.modelGroupPlaceholder')
              : t('catalogueBrowse.drilldown.modelGroupNeedsBrand')
          }
          data={modelOptions}
          value={model}
          onChange={(value) => updateUrl({ model: value, modelGroup: null })}
          disabled={!brand}
          clearable
          searchable
          w={240}
        />
        <Switch
          label={t('catalogueBrowse.drilldown.currentOnly')}
          checked={currentOnly}
          onChange={(event) => setCurrentOnly(event.currentTarget.checked)}
          data-testid="catalogue-current-only"
        />
      </Group>
      {generations.length > 0 && (
        <Chip.Group
          multiple={false}
          value={modelGroupKey ?? ALL_GENERATIONS}
          onChange={(value) => updateUrl({ model, modelGroup: value === ALL_GENERATIONS ? null : value })}
        >
          <Group gap="xs" role="group" aria-label={t('catalogueBrowse.drilldown.generations')} data-testid="catalogue-generations">
            <Chip value={ALL_GENERATIONS} size="sm">
              {t('catalogueBrowse.drilldown.allGenerations')}
            </Chip>
            {generations.map((g) => (
              <Chip key={g.key} value={g.key} size="sm">
                {generationLabel(g)}
              </Chip>
            ))}
          </Group>
        </Chip.Group>
      )}

      {labelsFailed && (
        <Alert icon={<CircleAlert size={16} />} color="red" title={t('catalogueBrowse.labelsLoadError.title')}>
          {t('catalogueBrowse.labelsLoadError.body')}
        </Alert>
      )}

      {stateAlert}

      <OverviewShellRegion
        header={<div />}
        actionBar={
          <>
            <ActionBar
              labels={actionBarLabels}
              searchValue={query}
              onSearchChange={setQuery}
              selection={{ count: selectedIds.size, onClear: () => setSelectedIds(new Set()) }}
              searchPlaceholder={t('catalogueBrowse.searchPlaceholder')}
              density={density}
              onDensityChange={setDensity}
              onRefresh={() => variantsQuery.refetch()}
              refreshing={variantsQuery.isRefetching}
              filterSlot={
                <div onClickCapture={() => setFacetsOpenedFor(facetsScope)}>
                  <ViewsAndFilters
                  labels={viewsAndFiltersLabels}
                  currentViewName={currentViewName}
                  views={savedViews.views}
                  onApplyView={applyView}
                  onSaveCurrentAsView={(name) =>
                    setAppliedViewId(savedViews.saveView(name, {
                      sort,
                      columnLayout: gridPrefs.columnLayout ?? undefined,
                      filters: predicates,
                    }))
                  }
                  onDeleteView={savedViews.deleteView}
                  onSetDefaultView={savedViews.setDefaultView}
                  fields={filterFields}
                  narrowPredicates={narrowPredicates}
                  predicates={predicates}
                  onPredicatesChange={(next) => {
                    setPredicates(next)
                    setAppliedViewId(null)
                  }}
                  onResetFilters={() => {
                    setPredicates([])
                    setAppliedViewId(null)
                  }}
                />
                </div>
              }
              columnsSlot={
                <ColumnConfigPanel
                  registry={columnRegistry}
                  layout={columnLayout}
                  onLayoutChange={gridPrefs.setColumnLayout}
                  labels={columnPanelLabels}
                />
              }
            />

            {selectedIds.size > 0 && (
              <SelectionBar
                count={selectedIds.size}
                onClear={() => setSelectedIds(new Set())}
                countLabel={(n) => t('catalogueBrowse.selection.count', { count: n })}
                clearLabel={t('catalogueBrowse.selection.clear')}
                actions={[
                  {
                    label: t('catalogueBrowse.selection.copyIds'),
                    icon: <Copy size={14} />,
                    onClick: () => navigator.clipboard.writeText([...selectedIds].join(', ')),
                  },
                ]}
              />
            )}
          </>
        }
      >
        <div onWheelCapture={armNextPage} onScrollCapture={armNextPage} onKeyDownCapture={armNextPage} onTouchMoveCapture={armNextPage}>
        <DataGrid<CatalogueVariantRead>
          columns={servedColumns}
          rows={browseAvailable ? rows : []}
          getRowId={(row) => row.id}
          sort={sort}
          onSortChange={setSort}
          sortableFields={sortableFields}
          density={density}
          onRowActivate={onSelectVariant}
          loading={scoped && !schemaFailed && (variantsQuery.isLoading || gridSchema === undefined)}
          refetching={variantsQuery.isRefetching && !variantsQuery.isLoading}
          fetchingNextPage={variantsQuery.isFetchingNextPage}
          hasNextPage={scrolledSinceLastPage && Boolean(variantsQuery.hasNextPage)}
          onLoadMore={loadNextPage}
          error={variantsQuery.isError || (scoped && schemaFailed) ? t('catalogueBrowse.loadError') : null}
          onRetry={() => (schemaFailed ? void refetchSchema() : void variantsQuery.refetch())}
          total={total}
          totalIsEstimate={totalIsEstimate}
          isFiltered={isFiltered}
          selection={{
            selectedIds,
            onSelectionChange: setSelectedIds,
            selectAllLabel: t('common.selectAllLabel'),
            selectRowLabel: (row) => t('common.selectRowLabel', { label: vehicleLabel([row.brandDisplayName, row.modelGroupName, row.variantName]) }),
          }}
          columnLayout={columnLayout}
          onColumnLayoutChange={gridPrefs.setColumnLayout}
          labels={dataGridLabels}
          emptyState={
            providerEmptyState ??
            (scoped
              ? {
                  icon: <Database size={24} />,
                  // KAN-917, KAN-932: «Nur aktuelle Modelle» narrows the page to what is still
                  // built, so an empty page then says so and points to the switch beside it —
                  // the provider may well list older versions.
                  title: t(currentOnly ? 'catalogueBrowse.emptyStateBuild.title' : 'catalogueBrowse.emptyState.title'),
                  description: currentOnly
                    ? `${t('catalogueBrowse.emptyStateBuild.description')} ${t('catalogueBrowse.emptyStateBuild.currentOnlyHint')}`
                    : t('catalogueBrowse.emptyState.description'),
                }
              : {
                  icon: <Database size={24} />,
                  title: t('catalogueBrowse.needsBrand.title'),
                  description: t('catalogueBrowse.needsBrand.description'),
                })
          }
          emptyFilteredState={
            providerEmptyState ?? {
              icon: <Database size={24} />,
              title: t('catalogueBrowse.emptyFilteredState.title'),
              description: t('catalogueBrowse.emptyFilteredState.description'),
            }
          }
        />
        </div>
      </OverviewShellRegion>
    </Stack>
  )
}

function codedCell(
  labelFor: (l: string, v: string) => string,
  listCode: string,
  variant: CatalogueVariantRead,
  field: 'fuelType' | 'bodyStyle' | 'drivetrain' | 'transmission',
) {
  const valueCode = variant[field]
  // KAN-1604: a code Nexotec has not mapped is told apart from a value the provider did not send.
  return valueCode ? labelFor(listCode, valueCode) : <UnmappedCodeValue codes={variant.unmappedCodes} field={field} absent="—" />
}

function formatChf(amount: string): string {
  const n = Number(amount)
  return Number.isFinite(n) ? formatCurrencyChf(n) : amount
}
