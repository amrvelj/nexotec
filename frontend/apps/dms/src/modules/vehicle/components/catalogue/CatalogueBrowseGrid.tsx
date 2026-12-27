import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Alert, Button, Chip, Group, Select, Stack, Switch, Text } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { CircleAlert, Copy, Database, Plug, ShieldOff, Unplug } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { formatCurrencyChf, formatNumber } from '../../../../shared/format'
import {
  type ColumnRegistryEntry,
  DataGrid,
  defaultColumnLayout,
  FilterEditor,
  type FilterPredicate,
  type GridColumnDef,
  GridFilterPanel,
  gridFilterChips,
  GridToolbar,
  type GridToolbarView,
  offeredPredicates,
  OverviewShellRegion,
  type SavedView,
  SelectionBar,
  type SortSpec,
  sortSpecFromQueryParam,
  sortSpecToQueryParam,
  toggleColumnVisibility,
} from '@nexotec/ui-kit'
import { useUiPreferencesContext } from '../../../../shared/UiPreferencesContext'
import { useGridPreferences } from '../../../../shared/grid/useGridPreferences'
import { useGridToolbarLabels } from '../../../../shared/grid/useGridToolbarLabels'
import { useFilterEditorLabels } from '../../../../shared/grid/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../../../../shared/grid/useGridFilterLabels'
import { useFilterConditionLabels } from '../../../../shared/grid/useFilterConditionLabels'
import { useSavedViews } from '../../../../shared/grid/useSavedViews'
import { api } from '../../../../api/client'
import {
  applyCatalogueFilters,
  buildCatalogueFilterFields,
  CATALOGUE_LABEL_LISTS,
  FACET_LIST_CODE,
  catalogueFilterScope,
  readLegacyCataloguePredicates,
} from '../../catalogueOptions'
import { fetchAllReferenceValues, LABEL_FIELD, resolveLanguage } from '../../../../shared/useReferenceValueOptions'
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
import { useDataGridLabels } from '../../../../shared/grid/useDataGridLabels'
import { vehicleLabel } from '../../vehicleLabels'
import { unmappedCodeText } from '../../unmappedCodes'
import { UnmappedCodeValue } from '../UnmappedCodeValue'
import { useSearchParamsPatch } from '../../../../shared/useSearchParamsPatch'
import { defaultVisibilityOf } from '../../../../shared/grid/gridDefaults'
import { sortableFieldsOf } from '../../../../shared/grid/gridSchema'
import { parseFiltersParam } from '../../../../shared/grid/filtersParam'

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

/** Mounted with the filter panel and each heading's filter editor: the user opened the filters, so the
 * facets of this scope are asked for (ADR-112 (4)) — never before, never for a scope nobody filtered. */
function FiltersShown({ onShown }: { onShown: () => void }) {
  useEffect(() => {
    onShown()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  return null
}

/**
 * The catalogue results grid — the drill-down (vehicle kind → brand →
 * model group), the provider's facets, the toolbar line (views,
 * search, filters, «Ansicht»), selection. **Live on the identAPI** (ADR-112, KAN-548): the brands, the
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
  // opened a filter in this scope** — «Filter» or a heading's sign (ADR-112 (4)): a
  // scope change — kind, brand, model group — costs its page and its model
  // groups, never four facet requests nobody looked at; the facets come when
  // a filter is opened again.
  const facetsScope = `${vehicleKind}|${brand ?? ''}|${scopeModel ?? ''}|${modelGroupKey ?? ''}`
  const [facetsOpenedFor, setFacetsOpenedFor] = useState<string | null>(null)
  // The memory is cleared the moment the scope changes — during this very
  // render (React's derived-state pattern), so the query never sees "opened"
  // for a scope the user has not opened a filter in. Coming back to a
  // scope opened earlier costs nothing until a filter is opened again, even once the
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

  // KAN-1604: a column holding «Unbekannt (Code 11)» starts wide enough for it in the user's language,
  // since the number is its point; about two more characters are its hint icon.
  const unmappedFitChars = useMemo(() => {
    const longest = new Map<string, number>()
    for (const unmapped of rows.flatMap((row) => row.unmappedCodes ?? [])) {
      longest.set(unmapped.field, Math.max(longest.get(unmapped.field) ?? 0, unmappedCodeText(t, unmapped).length + 2))
    }
    return longest
  }, [rows, t])

  // The registry's default columns (the variant stays, locked), its bundled copy's until the served
  // one answers (KAN-946); the cells are this grid's own.
  const servedColumns: GridColumnDef<CatalogueVariantRead>[] = useMemo(() => {
    const defaults = defaultVisibilityOf(gridSchema, '/v1/catalogue/variants')
    return columns.map((c) => {
      const defaultVisible = Boolean(c.meta?.locked) || (defaults.get(String(c.id)) ?? c.meta?.defaultVisible ?? true)
      return { ...c, meta: { ...c.meta, defaultVisible, fitChars: unmappedFitChars.get(String(c.id)) } }
    })
  }, [columns, gridSchema, unmappedFitChars])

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
  const conditionLabels = useFilterConditionLabels()
  const toolbarLabels = useGridToolbarLabels()
  const editorLabels = useFilterEditorLabels()
  const filterPanelLabels = useGridFilterPanelLabels()
  const headingFilterLabels = useHeadingFilterLabels()
  const sortedBy = useGridSortedByLabel()

  const isFiltered = debouncedQuery.length > 0 || predicates.length > 0 || modelGroupKey !== null || model !== null
  const narrowed = debouncedQuery.length > 0 || predicates.length > 0

  // KAN-1207 (UIR-04; ADR-377 (1)): the toolbar line. One standard view, «Alle Varianten», counted over the
  // drill-down's scope without the search and the filters: the total of the last page read with nothing narrowing
  // it, kept per scope. No read of its own — a page read stores every row it returns as master data, and a row only
  // counted is never shown (ADR-112 (4); «a shown row is stored once»). A link that opens narrowed shows no count
  // until a page of the whole scope has been read.
  const countScope = `${facetsScope}|${mode}|${currentOnly}`
  const [scopeCounts, setScopeCounts] = useState<Record<string, { total: number; totalIsEstimate: boolean }>>({})
  useEffect(() => {
    if (narrowed || !firstPage || firstPage.state !== 'ok' || firstPage.total === null || firstPage.total === undefined) return
    const total = firstPage.total
    setScopeCounts((counts) =>
      counts[countScope]?.total === total && counts[countScope]?.totalIsEstimate === firstPage.totalIsEstimate
        ? counts
        : { ...counts, [countScope]: { total, totalIsEstimate: firstPage.totalIsEstimate ?? false } },
    )
  }, [narrowed, firstPage, countScope])
  const allCount = scopeCounts[countScope] ?? null

  /** A field's one filter (ADR-102) replaced, or dropped with `null`: the view is now the user's own. */
  const setFieldFilter = (fieldId: string, next: FilterPredicate | null) => {
    setPredicates([...predicates.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])
    setAppliedViewId(null)
  }

  const applyView = (view: SavedView) => {
    setAppliedViewId(view.id)
    if (view.snapshot.sort) setSort(view.snapshot.sort)
    if (view.snapshot.columnLayout) gridPrefs.setColumnLayout(view.snapshot.columnLayout)
    setPredicates(view.snapshot.filters ?? [])
  }
  // ADR-102: an own view whose filters the grid narrowed is no tab's (KAN-475: judged against the scope, not the
  // facets, which may still be loading).
  const appliedView = savedViews.views.find((v) => v.id === appliedViewId)
  const ownViewId =
    appliedView && narrowPredicates(appliedView.snapshot.filters ?? []).length === (appliedView.snapshot.filters ?? []).length
      ? appliedView.id
      : null
  const toolbarViews: GridToolbarView[] = [
    {
      id: 'all',
      label: t('catalogueBrowse.allVariantsView'),
      count: allCount?.total ?? null,
      countIsEstimate: allCount?.totalIsEstimate ?? false,
    },
    ...savedViews.views.map((own) => ({ id: own.id, label: own.name, own: true, isDefault: own.isDefault })),
  ]
  const selectView = (id: string) => {
    if (id === 'all') {
      setAppliedViewId(null)
      setPredicates([])
      return
    }
    const own = savedViews.views.find((v) => v.id === id)
    if (own) applyView(own)
  }
  const clearSearchAndFilters = () => {
    setQuery('')
    setPredicates([])
    setAppliedViewId(null)
  }

  // ADR-112 (4): opening the filters — «Filter» or a heading's sign — asks for this scope's facets, once.
  const filtersShown = () => setFacetsOpenedFor(facetsScope)
  // The coded fields come with the facets: until they arrive their headings still offer the filter, which then
  // asks for them; a coded field the facets left without a value offers none.
  const facetsPending = brand !== null && facetsQuery.data === undefined && !facetsQuery.isError
  const headingFilterIds = useMemo(() => {
    const ids = new Set(filterFields.map((f) => f.id))
    if (facetsPending) for (const field of Object.keys(FACET_LIST_CODE)) ids.add(field)
    return ids
  }, [filterFields, facetsPending])

  /** The one filter editor (ADR-377 (2)) for a field, as a heading's sign and «Filter» open it. */
  const renderEditor = (fieldId: string, nav: { onClose: () => void; onBack?: () => void }) => {
    const field = filterFields.find((f) => f.id === fieldId)
    if (!field) {
      if (!(fieldId in FACET_LIST_CODE) || !facetsPending) return null
      return (
        <>
          <FiltersShown onShown={filtersShown} />
          <Text size="sm" c="dimmed" p="sm">
            {t('common.loading')}
          </Text>
        </>
      )
    }
    const shown = !columnLayout.hidden.includes(fieldId) && servedColumns.some((c) => c.id === fieldId)
    const entry = columnRegistry.find((e) => e.id === fieldId)
    return (
      <>
        <FiltersShown onShown={filtersShown} />
        <FilterEditor
          field={field}
          predicate={predicates.find((p) => p.fieldId === fieldId)}
          onChange={(next) => setFieldFilter(fieldId, next)}
          sort={
            shown && sortableFields.has(fieldId)
              ? { direction: sort[0]?.field === fieldId ? sort[0].direction : null, onSort: (direction) => setSort([{ field: fieldId, direction }]) }
              : undefined
          }
          onHide={
            shown && entry && !entry.locked
              ? () => {
                  gridPrefs.setColumnLayout(toggleColumnVisibility(columnLayout, fieldId, false, false))
                  nav.onClose()
                }
              : undefined
          }
          onClose={nav.onClose}
          onBack={nav.onBack}
          labels={editorLabels}
        />
      </>
    )
  }

  const toolbar = (
    <GridToolbar
      views={toolbarViews}
      activeViewId={appliedViewId ? ownViewId : predicates.length === 0 ? 'all' : null}
      onSelectView={selectView}
      ownViews={{
        onSave: (name) =>
          setAppliedViewId(savedViews.saveView(name, { sort, columnLayout: gridPrefs.columnLayout ?? undefined, filters: predicates })),
        onSetDefault: savedViews.setDefaultView,
        onDelete: (id) => {
          savedViews.deleteView(id)
          if (appliedViewId === id) setAppliedViewId(null)
        },
      }}
      search={{ value: query, onChange: setQuery, placeholder: t('catalogueBrowse.searchPlaceholder') }}
      filter={{
        count: predicates.length,
        chips: gridFilterChips(predicates, filterFields, conditionLabels, (fieldId) => setFieldFilter(fieldId, null)),
        onClearAll: () => {
          setPredicates([])
          setAppliedViewId(null)
        },
        panel: (close, fieldId) => (
          <>
            <FiltersShown onShown={filtersShown} />
            <GridFilterPanel
              fields={filterFields}
              predicates={predicates}
              onClose={close}
              initialFieldId={fieldId}
              renderEditor={(id, nav) => renderEditor(id, nav)}
              labels={filterPanelLabels}
            />
          </>
        ),
      }}
      density={density}
      onDensityChange={setDensity}
      columns={{ registry: columnRegistry, layout: columnLayout, onLayoutChange: gridPrefs.setColumnLayout }}
      onRefresh={() => void variantsQuery.refetch()}
      refreshing={variantsQuery.isRefetching}
      selection={{ count: selectedIds.size, onClear: () => setSelectedIds(new Set()) }}
      labels={toolbarLabels}
    />
  )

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
          selectedIds.size > 0 ? (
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
          ) : null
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
          labels={{ ...dataGridLabels, sortedBy }}
          toolbar={toolbar}
          headingFilters={{
            columnIds: headingFilterIds,
            filteredIds: new Set(predicates.map((p) => p.fieldId)),
            renderEditor: (columnId, onClose) => renderEditor(columnId, { onClose }),
            labels: headingFilterLabels,
          }}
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
              action: narrowed ? (
                <Button variant="default" onClick={clearSearchAndFilters}>
                  {t('catalogueBrowse.emptyFilteredState.action')}
                </Button>
              ) : undefined,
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
