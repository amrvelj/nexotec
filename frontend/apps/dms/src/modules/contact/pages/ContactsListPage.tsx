import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Alert, Button, Group, Stack } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useInfiniteQuery, useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, ExternalLink, Printer, Users } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  PageTitle,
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
  registryFromColumns,
  resolveColumnLayout,
  type SavedView,
  SelectionBar,
  type SortSpec,
  sortSpecFromQueryParam,
  sortSpecToQueryParam,
  toggleColumnVisibility,
  useSetBreadcrumb,
  PrimaryActionButton,
} from '@nexotec/ui-kit'
import { closeOnly } from '../../../shared/closeOnly'
import { useUiPreferencesContext } from '../../../shared/UiPreferencesContext'
import { useGridPreferences } from '../../../shared/grid/useGridPreferences'
import { useFilterConditionLabels } from '../../../shared/grid/useFilterConditionLabels'
import { useGridToolbarLabels } from '../../../shared/grid/useGridToolbarLabels'
import { useFilterEditorLabels } from '../../../shared/grid/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../../../shared/grid/useGridFilterLabels'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { useSavedViews } from '../../../shared/grid/useSavedViews'
import { useCountryOptions } from '../hooks/useCountryOptions'
import { useAdvisorOptions } from '../../../shared/useAdvisorOptions'
import { useContactGroups } from '../hooks/useContactGroups'
import { api, ApiError } from '../../../api/client'
import { useAuth } from '../../../auth/AuthContext'
import { useCanWrite } from '../../../auth/useCanWrite'
import { useReadsScreen } from '../../../auth/useReadsScreen'
import { buildContactRowMenu } from '../components/contactRowMenu'
import { ContactBlockDialog, type ContactBlockKind } from '../components/contact-detail/ContactBlockDialog'
import { ContactCreateDialog } from '../components/ContactCreateDialog'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { defaultVisibilityOf } from '../../../shared/grid/gridDefaults'
import { sortableFieldsOf } from '../../../shared/grid/gridSchema'
import { applyContactFilters, buildContactFilterFields } from '../contactOptions'
import { todayLocalIsoDate } from '../../../shared/format'
import { contactName } from '../../../shared/displayNames'
import { exportRowsToCsv, printRows, type ExportColumn } from '../../../shared/grid/gridExport'
import type { ContactPage, ContactRead, GridSchemaRead, SalesContractRead, SalesOfferRead } from '../../../api/types'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { useDataGridLabels } from '../../../shared/grid/useDataGridLabels'
import { useRowMenuLinkLabels } from '../../../shared/grid/useRowMenuLinkLabels'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { parseFiltersParam } from '../../../shared/grid/filtersParam'
import { contactViewOf, contactViews, type ContactViewId } from '../contactViews'
import { buildContactListColumns } from '../columns/contactListColumns'

const GRID_KEY = 'mdm.contacts.list'
const DEFAULT_SORT: SortSpec[] = [{ field: 'updatedAt', direction: 'desc' }]

// § ADR-056 — "grid state (search, filter, sort, tab, scope) lives in the
// URL, and the URL is the shareable unit. Layout and density stay out of
// it; those are the reader's own ergonomics, and belong on the user
// preference record." Column layout/density already come from
// useGridPreferences/useUiPreferencesContext, not this file's own state —
// only search/sort/filters are URL-synced below.



export function ContactsListPage() {
  const { t, i18n } = useTranslation()
  const dataGridLabels = useDataGridLabels()
  const rowMenuLinkLabels = useRowMenuLinkLabels()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  // KAN-464 Q3: whether the row menu offers the customer role's actions.
  // KAN-1649: «Neuer Kontakt» and every row action that changes the contact.
  const mayWriteContact = useCanWrite('contacts')
  const mayWriteCustomerRole = useCanWrite('contact_customer_role')
  // KAN-884 (ADR-104): the row menu offers «Neue Offerte» / «Neuer Vertrag» only to a role that may write them.
  const canCreateOffer = useCanWrite('sales_offers')
  const canCreateContract = useCanWrite('sales_contracts')
  useSetBreadcrumb([t('shell.nav.masterData'), t('shell.nav.contacts')])
  const navigate = useNavigate()
  // KAN-377 (D-A-04), KAN-872: "New offer" / "New contract" only for a user who
  // reads Verkauf — else the API answers 404 or 403 on `/sales/*`.
  const { user } = useAuth()
  const readsSales = useReadsScreen('/sales')
  const { density, setDensity } = useUiPreferencesContext()
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: DEFAULT_SORT })
  const savedViews = useSavedViews(GRID_KEY)
  // KAN-1107: every URL write patches the params; several in one handler compose.
  const [searchParams, updateUrl] = useSearchParamsPatch()
  const { options: countryOptions } = useCountryOptions()
  const { options: advisorOptions } = useAdvisorOptions()
  // KAN-1132: the two stable parts, not the hook's result (new each render),
  // so the columns below are built once, not on every column toggle.
  const { items: contactGroupItems, label: contactGroupLabel } = useContactGroups()
  // KAN-461 PR-2: the grid's served column registry (`GET /contacts/grid-schema`).
  const { data: gridSchema, isError: schemaFailed, refetch: refetchSchema } = useQuery({
    queryKey: ['grid-schema', 'contacts'],
    queryFn: () => api.get<GridSchemaRead>('/contacts/grid-schema'),
    staleTime: Infinity,
  })
  const sortableFields = useMemo(() => sortableFieldsOf(gridSchema), [gridSchema])
  const contactGroupOptions = useMemo(
    () => contactGroupItems.map((item) => ({ value: item.valueCode, label: contactGroupLabel(item.valueCode) })),
    [contactGroupItems, contactGroupLabel],
  )

  // ISO 3166-1 alpha-2 -> localised country name, for the `nationality`
  // and `addressCountry` columns. Falls back to the raw code while the
  // reference list is still loading or for a code the list doesn't carry.
  const countryLabel = useMemo(() => {
    const byCode = new Map(countryOptions.map((o) => [o.value, o.label]))
    return (code: string | null | undefined): string => (code ? (byCode.get(code) ?? code) : '')
  }, [countryOptions])

  // "Pasting that URL reproduces the screen" — sort and filters are read
  // straight from the URL on every render (no local mirror to go stale
  // against a pasted/back-navigated URL); the preference is only the
  // fallback for "what to show when there's no URL state yet at all."
  const sort = searchParams.get('sort') ? sortSpecFromQueryParam(searchParams.get('sort')) : gridPrefs.sort
  const urlPredicates = parseFiltersParam(searchParams.get('filters'))


  const setSort = (next: SortSpec[]) => {
    gridPrefs.setSort(next) // persists as the future default too (U-01/U-09)
    updateUrl({ sort: sortSpecToQueryParam(next) ?? null })
  }

  const setPredicates = (next: FilterPredicate[]) => {
    updateUrl({ filters: next.length > 0 ? JSON.stringify(next) : null })
  }
  /** A field's one filter (ADR-102) replaced, or dropped with `null`: the view is now the user's own. */
  const setFieldFilter = (fieldId: string, next: FilterPredicate | null) => {
    setPredicates([...predicates.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])
    setAppliedViewId(null)
  }

  // Search stays local while typing (immediate, no per-keystroke URL
  // churn) and is written to the URL debounced, alongside the fetch —
  // initialized from the URL so a pasted link still opens with the right
  // search text in the box.
  const [query, setQuery] = useState(() => searchParams.get('q') ?? '')
  const [debouncedQuery] = useDebouncedValue(query, 250)
  useEffect(() => {
    updateUrl({ q: debouncedQuery || null })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debouncedQuery])

  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set())
  // KAN-44 — the credit-block set/clear form is reachable from the shared
  // row menu on this surface too (ADR-061), not only the detail screen.
  const [blockDialog, setBlockDialog] = useState<{ contact: ContactRead; kind: ContactBlockKind } | null>(null)
  // FR-05 / FR-20 — creating a contact opens the shared dialog over the
  // list, not a navigation. `/contacts/new` renders the same dialog for a
  // pasted link (App.tsx → ContactCreatePage).
  const [createOpen, setCreateOpen] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const queryClient = useQueryClient()
  const offerCreateKey = useIdempotencyKey()
  const contractCreateKey = useIdempotencyKey()

  const columns: GridColumnDef<ContactRead>[] = useMemo(
    () => buildContactListColumns({ t, locale, countryLabel, contactGroupLabel }),
    [t, locale, countryLabel, contactGroupLabel]
  )

  // KAN-461 PR-2 (ADR-179): which columns show by default, sort and filter
  // is the endpoint's registry — no hand list here. The default columns are
  // the bundled copy's until the served one answers (KAN-946).
  const defaultVisible = useMemo(
    () => defaultVisibilityOf(gridSchema, '/v1/contacts'),
    [gridSchema]
  )
  const columnRegistry: ColumnRegistryEntry[] = useMemo(
    () =>
      // The registry decides (KAN-461); a column it does not know is hidden. A column the list
      // shows by itself as the width allows (`meta.auto`) is shown by default while it fits.
      registryFromColumns(columns).map((entry) => ({ ...entry, defaultVisible: defaultVisible.get(entry.id) ?? false })),
    [columns, defaultVisible]
  )

  // § ADR-058 — the filter fields are the served schema's (KAN-461 PR-2),
  // the advisor and contact groups their own selects.
  const filterFields = useMemo(
    () => buildContactFilterFields(t, gridSchema, advisorOptions, contactGroupOptions),
    [t, gridSchema, advisorOptions, contactGroupOptions]
  )
  // KAN-458: a predicate from the URL or a saved view that this grid does
  // not offer is neither sent nor shown as an active filter.
  const predicates = offeredPredicates(urlPredicates, filterFields)

  // The effective layout: the user's saved one, or the module default
  // (which honours each column's `defaultVisible`). DataGrid,
  // the toolbar's column chooser and the export column set all read the SAME value,
  // so "what you see" is one definition — never the grid showing every
  // column just because no preference has been saved yet.
  const columnLayout = useMemo(
    () => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry),
    [gridPrefs.columnLayout, columnRegistry]
  )
  const conditionLabels = useFilterConditionLabels()
  const toolbarLabels = useGridToolbarLabels()
  const editorLabels = useFilterEditorLabels()
  const filterPanelLabels = useGridFilterPanelLabels()
  const headingFilterLabels = useHeadingFilterLabels()
  const sortedBy = useGridSortedByLabel()

  const sortParam = sortSpecToQueryParam(sort)

  const { data, fetchNextPage, hasNextPage, isFetchingNextPage, isLoading, isError, refetch, isRefetching } =
    useInfiniteQuery({
      queryKey: ['contacts', GRID_KEY, debouncedQuery, sortParam, predicates],
      queryFn: async ({ pageParam }: { pageParam: string | null }) => {
        const params = new URLSearchParams()
        if (debouncedQuery) params.set('q', debouncedQuery)
        if (sortParam) params.set('sort', sortParam)
        applyContactFilters(params, predicates, filterFields)
        params.set('limit', '50')
        if (pageParam) params.set('cursor', pageParam)
        return api.get<ContactPage>(`/contacts?${params.toString()}`)
      },
      initialPageParam: null as string | null,
      getNextPageParam: (lastPage) => lastPage.nextCursor,
      // Filters are read through the schema: wait for it, so a link's
      // predicate is sent, not dropped while the schema loads.
      enabled: gridSchema !== undefined,
    })

  const rows = useMemo(() => data?.pages.flatMap((page) => page.items) ?? [], [data])
  const total = data?.pages[0]?.total ?? null
  const totalIsEstimate = data?.pages[0]?.totalIsEstimate ?? false

  // The tabs' views (Anto, answer 1 «A»), each counted by a one-row read of its filters.
  const views = useMemo(() => contactViews(filterFields, user?.id ?? null), [filterFields, user?.id])
  const viewCounts = useQueries({
    queries: views.map((view) => ({
      queryKey: ['contacts', 'view-count', view.id, view.predicates],
      queryFn: () => {
        const params = new URLSearchParams()
        applyContactFilters(params, view.predicates, filterFields)
        params.set('limit', '1')
        return api.get<ContactPage>(`/contacts?${params.toString()}`)
      },
      enabled: gridSchema !== undefined,
    })),
    // Only the counts reach the page: a write marking every answer stale (KAN-993) re-renders
    // nothing, so a column toggle stays one grid commit (KAN-1158).
    combine: (results) => results.map((result) => (result.data ? { total: result.data.total, totalIsEstimate: result.data.totalIsEstimate } : null)),
  })

  // D-25 — Export and Print operate on the SELECTED rows in the CURRENTLY
  // VISIBLE columns, in their on-screen order. `visibleColumnIds` is the
  // same resolution DataGrid does for rendering, so "what you see is what
  // you get" is literally true.
  const visibleColumnIds = useMemo(
    () => resolveColumnLayout(columnRegistry, columnLayout).visibleOrder,
    [columnRegistry, columnLayout]
  )

  const exportColumns: ExportColumn<ContactRead>[] = useMemo(() => {
    const byId = new Map(columns.map((c) => [String(c.id), c]))
    return visibleColumnIds
      .map((id) => byId.get(id))
      .filter((c): c is GridColumnDef<ContactRead> => Boolean(c))
      .map((c) => ({
        header: typeof c.header === 'string' ? c.header : String(c.id),
        value: (row: ContactRead) => {
          const raw = c.meta?.exportValue?.(row)
          return raw == null ? '' : String(raw)
        },
      }))
  }, [columns, visibleColumnIds])

  const selectedRows = useMemo(() => rows.filter((row) => selectedIds.has(row.id)), [rows, selectedIds])

  const exportSelection = () => {
    const stamp = todayLocalIsoDate()
    exportRowsToCsv(`contacts_${stamp}.csv`, exportColumns, selectedRows)
  }
  const printSelection = () => {
    printRows(t('contactsList.title'), exportColumns, selectedRows)
  }

  // Row-menu handlers this surface can do without a modal (link-vehicle
  // and merge stay on the detail screen — same posture ValuationsListPage
  // takes). "New offer" is the same POST-then-PATCH sequence
  // ContactDetailPage runs, started from the row.
  //
  // KAN-266 — each passes its contact as the request: a retry for the same
  // contact keeps its key and replays the first create, another contact
  // gets a new key. As on the contact screen, a retry after a PATCH that
  // landed with its response lost is a version conflict, not a second offer.
  //
  // KAN-273 (ADR-035): a failed create is said above the grid; the retry
  // from the same row carries the same key.
  const createOfferForContact = async (contactId: string) => {
    setActionError(null)
    try {
      const created = await api.post<SalesOfferRead>('/sales/offers', undefined, offerCreateKey.headers([contactId]))
      const updated = await api.patch<SalesOfferRead>(
        `/sales/offers/${created.id}`,
        { contactId },
        { 'If-Match': String(created.version) },
      )
      offerCreateKey.renew()
      navigate(`/sales/offers/${updated.id}`)
    } catch (err) {
      setActionError(apiRefusalText(t, err, 'contactsList.createOfferError'))
    }
  }

  // KAN-58 — "New contract", the contact→contract entry point. Simpler
  // than the offer flow above: ContractCreate accepts contactId directly,
  // so this is one POST, not POST-then-PATCH.
  const createContractForContact = async (contactId: string) => {
    setActionError(null)
    try {
      const body = { contactId }
      const created = await api.post<SalesContractRead>('/sales/contracts', body, contractCreateKey.headers(body))
      contractCreateKey.renew()
      navigate(`/sales/contracts/${created.id}`)
    } catch (err) {
      setActionError(apiRefusalText(t, err, 'contactsList.createContractError'))
    }
  }

  // KAN-308 (ADR-035): a refused toggle is said above the grid like a
  // failed create — a user who believes they flagged a contact
  // do-not-contact (ADR-065) must not be left thinking so. A version
  // conflict means the row changed elsewhere: the grid is refetched so the
  // next click carries the current version.
  const toggleDoNotContact = async (row: ContactRead) => {
    setActionError(null)
    try {
      await api.patch<ContactRead>(
        `/contacts/${row.id}`,
        { lifecycleStatus: row.lifecycleStatus === 'do_not_contact' ? 'active' : 'do_not_contact' },
        { 'If-Match': String(row.version) },
      )
      void queryClient.invalidateQueries({ queryKey: ['contacts'] })
    } catch (err) {
      setActionError(apiRefusalText(t, err, 'contactsList.doNotContactError'))
      if (err instanceof ApiError && err.status === 409) void queryClient.invalidateQueries({ queryKey: ['contacts'] })
    }
  }

  const isFiltered = debouncedQuery.length > 0 || predicates.length > 0

  const applyView = (view: SavedView) => {
    setAppliedViewId(view.id)
    if (view.snapshot.sort) setSort(view.snapshot.sort)
    if (view.snapshot.columnLayout) gridPrefs.setColumnLayout(view.snapshot.columnLayout)
    setPredicates(view.snapshot.filters ?? [])
  }

  // The tabs (ADR-377 (1)): the standard views, then the user's own (KAN-1284). The current one is
  // the own view applied, else the standard view whose filters these are exactly.
  const standardViewId: ContactViewId | null = appliedViewId ? null : contactViewOf(predicates, views)
  // ADR-102: an own view whose filters the grid narrowed is not the one shown — no tab is current.
  const appliedView = savedViews.views.find((v) => v.id === appliedViewId)
  const ownViewId =
    appliedView && offeredPredicates(appliedView.snapshot.filters ?? [], filterFields).length === (appliedView.snapshot.filters ?? []).length
      ? appliedView.id
      : null
  const toolbarViews: GridToolbarView[] = [
    ...views.map((view, i) => {
      const counted = viewCounts[i]
      return {
        id: view.id,
        label: t(`contactsList.views.${view.id}`),
        count: counted?.total ?? null,
        countIsEstimate: counted?.totalIsEstimate ?? false,
      }
    }),
    ...savedViews.views.map((view) => ({ id: view.id, label: view.name, own: true, isDefault: view.isDefault })),
  ]
  const selectView = (id: string) => {
    const standard = views.find((view) => view.id === id)
    if (standard) {
      setPredicates(standard.predicates)
      setAppliedViewId(null)
      return
    }
    const own = savedViews.views.find((view) => view.id === id)
    if (own) applyView(own)
  }

  /** The one filter editor (ADR-377 (2)) for a field, as a heading's sign and «Filter» open it. */
  const renderEditor = (fieldId: string, nav: { onClose: () => void; onBack?: () => void }) => {
    const field = filterFields.find((f) => f.id === fieldId)
    if (!field) return null
    const shown = !columnLayout.hidden.includes(fieldId) && columns.some((c) => c.id === fieldId)
    const entry = columnRegistry.find((e) => e.id === fieldId)
    return (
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
                gridPrefs.setColumnLayout(toggleColumnVisibility(columnLayout, fieldId, false, Boolean(entry.auto)))
                nav.onClose()
              }
            : undefined
        }
        onClose={nav.onClose}
        onBack={nav.onBack}
        labels={editorLabels}
      />
    )
  }

  const toolbar = (
    <GridToolbar
      views={toolbarViews}
      activeViewId={appliedViewId ? ownViewId : standardViewId}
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
      search={{ value: query, onChange: setQuery, placeholder: t('contactsList.searchPlaceholder') }}
      filter={{
        count: predicates.length,
        chips: gridFilterChips(predicates, filterFields, conditionLabels, (fieldId) => setFieldFilter(fieldId, null)),
        onClearAll: () => {
          setPredicates([])
          setAppliedViewId(null)
        },
        panel: (close, fieldId) => (
          <GridFilterPanel
            fields={filterFields}
            predicates={predicates}
            onClose={close}
            initialFieldId={fieldId}
            renderEditor={(id, nav) => renderEditor(id, nav)}
            labels={filterPanelLabels}
          />
        ),
      }}
      density={density}
      onDensityChange={setDensity}
      columns={{ registry: columnRegistry, layout: columnLayout, onLayoutChange: gridPrefs.setColumnLayout }}
      onRefresh={() => void refetch()}
      refreshing={isRefetching}
      selection={{ count: selectedIds.size, onClear: () => setSelectedIds(new Set()) }}
      labels={toolbarLabels}
    />
  )

  return (
    <Stack gap="md">
      <Group justify="space-between">
        <PageTitle>{t('contactsList.title')}</PageTitle>
        {mayWriteContact && (
          <PrimaryActionButton onClick={() => setCreateOpen(true)}>{t('contactsList.newContact')}</PrimaryActionButton>
        )}
      </Group>

      {actionError && (
        <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setActionError(null)}>
          {actionError}
        </Alert>
      )}

      {selectedIds.size > 0 ? (
        <SelectionBar
          count={selectedIds.size}
          onClear={() => setSelectedIds(new Set())}
          countLabel={(n) => t('contactsList.selection.count', { count: n })}
          clearLabel={t('contactsList.selection.clear')}
          actions={[
            {
              // D-25 — the SELECTED rows in the CURRENTLY VISIBLE
              // columns, as a real CSV file. Not "copy IDs".
              label: t('contactsList.selection.export'),
              icon: <Download size={14} />,
              onClick: exportSelection,
            },
            {
              label: t('contactsList.selection.print'),
              icon: <Printer size={14} />,
              onClick: printSelection,
            },
          ]}
        />
      ) : null}

        <DataGrid<ContactRead>
          columns={columns}
          rows={rows}
          getRowId={(row) => row.id}
          sort={sort}
          onSortChange={setSort}
          sortableFields={sortableFields}
          density={density}
          toolbar={toolbar}
          rowHref={(row) => `/contacts/${row.id}`}
          rowMenuLinkLabels={rowMenuLinkLabels}
          linkComponent={Link}
          loading={!schemaFailed && (isLoading || gridSchema === undefined)}
          refetching={isRefetching && !isLoading}
          fetchingNextPage={isFetchingNextPage}
          hasNextPage={Boolean(hasNextPage)}
          onLoadMore={() => fetchNextPage()}
          error={isError || schemaFailed ? t('contactsList.loadError') : null}
          onRetry={() => (schemaFailed ? void refetchSchema() : void refetch())}
          total={total}
          totalIsEstimate={totalIsEstimate}
          isFiltered={isFiltered}
          selection={{
            selectedIds,
            onSelectionChange: setSelectedIds,
            selectAllLabel: t('common.selectAllLabel'),
            selectRowLabel: (row) => t('common.selectRowLabel', { label: contactName(row) || row.contactNumber }),
          }}
          columnLayout={columnLayout}
          onColumnLayoutChange={gridPrefs.setColumnLayout}
          headingFilters={{
            columnIds: new Set(filterFields.map((f) => f.id)),
            filteredIds: new Set(predicates.map((p) => p.fieldId)),
            renderEditor: (columnId, onClose) => renderEditor(columnId, { onClose }),
            labels: headingFilterLabels,
          }}
          labels={{ ...dataGridLabels, sortedBy }}
          emptyState={{
            icon: <Users size={24} />,
            title: t('contactsList.emptyState.title'),
            description: t('contactsList.emptyState.description'),
            action: mayWriteContact ? <Button onClick={() => setCreateOpen(true)}>{t('contactsList.newContact')}</Button> : undefined,
          }}
          emptyFilteredState={{
            icon: <Users size={24} />,
            title: t('contactsList.emptyFilteredState.title'),
            description: t('contactsList.emptyFilteredState.description'),
            action: (
              <Button
                variant="default"
                onClick={() => {
                  setQuery('')
                  setPredicates([])
                  setAppliedViewId(null)
                }}
              >
                {t('contactsList.emptyFilteredState.action')}
              </Button>
            ),
          }}
          rowActions={(row) => {
            // KAN-44 / ADR-061 — the SAME builder the detail screen's
            // header/overflow uses, so "New offer" / "New contract" can't
            // drift between the two surfaces. Link-vehicle and merge are
            // modal-heavy and stay on the detail screen.
            const menu = buildContactRowMenu(t, row, {
              onNewOffer: readsSales && canCreateOffer ? () => void createOfferForContact(row.id) : undefined,
              onNewContract:
                readsSales && canCreateContract ? () => void createContractForContact(row.id) : undefined,
              onCopyContactNumber: () => void navigator.clipboard.writeText(row.contactNumber),
              onToggleDoNotContact: () => void toggleDoNotContact(row),
              onManageCreditBlock: () => setBlockDialog({ contact: row, kind: 'credit' }),
              onManageBlock: () => setBlockDialog({ contact: row, kind: 'contact' }),
            }, { mayWriteContact, mayWriteCustomerRole })
            return {
              navigate: [
                {
                  label: t('contactsList.rowActions.open'),
                  icon: <ExternalLink size={16} />,
                  onClick: () => navigate(`/contacts/${row.id}`),
                },
              ],
              ...menu.overflow,
            }
          }}
        />

      {blockDialog && (
        <ContactBlockDialog
          kind={blockDialog.kind}
          opened
          onClose={() => setBlockDialog(closeOnly(blockDialog))}
          contact={blockDialog.contact}
          onSaved={() => {
            setBlockDialog(closeOnly(blockDialog))
            void queryClient.invalidateQueries({ queryKey: ['contacts'] })
          }}
        />
      )}

      <ContactCreateDialog
        opened={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreated={(contact) => {
          setCreateOpen(false)
          void queryClient.invalidateQueries({ queryKey: ['contacts'] })
          navigate(`/contacts/${contact.id}`)
        }}
        onOpenExisting={(contactId) => navigate(`/contacts/${contactId}`)}
      />
    </Stack>
  )
}
