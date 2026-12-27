import { useEffect, useMemo, useState, type ChangeEvent } from 'react'
import { Alert, Badge, Button, Card, Group, Select, Stack, Text, TextInput, Tooltip } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Languages, Pencil, ShieldCheck } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  DataGrid,
  FilterEditor,
  type FilterPredicate,
  FormDialog,
  GridFilterPanel,
  gridFilterChips,
  GridToolbar,
  type GridToolbarView,
  offeredPredicates,
  type SavedView,
  toggleColumnVisibility,
  InlineEditField,
  defaultColumnLayout,
  semantic,
  slate,
  sortRowsInBrowser,
  type GridColumnDef,
  type RowMenuGroups,
  PrimaryActionButton,
} from '@nexotec/ui-kit'
import { api, ApiError } from '../../../api/client'
import { useCanWrite } from '../../../auth/useCanWrite'
import { useGridToolbarLabels } from '../../../shared/grid/useGridToolbarLabels'
import { useFilterEditorLabels } from '../../../shared/grid/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../../../shared/grid/useGridFilterLabels'
import { useFilterConditionLabels } from '../../../shared/grid/useFilterConditionLabels'
import { useSavedViews } from '../../../shared/grid/useSavedViews'
import { parseFiltersParam } from '../../../shared/grid/filtersParam'
import { useDataGridLabels } from '../../../shared/grid/useDataGridLabels'
import { useGridPreferences } from '../../../shared/grid/useGridPreferences'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { useSortInUrl } from '../../../shared/grid/useSortInUrl'
import { useUiPreferencesContext } from '../../../shared/UiPreferencesContext'
import { apiRefusalText, isStaleVersion, refusedField } from '../../../shared/apiRefusal'
import { useInlineEditRefusal } from '../../../shared/useInlineEditRefusal'
import type { ReferenceValueRead } from '../../../api/types'
import { REFERENCE_LIST_CODES, type ReferenceListCode } from '../referenceLists'
import { LANGUAGE_ENDONYMS, LANGUAGE_ORDER } from '../../../i18n/languageEndonyms'
import { SUPPORTED_LANGUAGES, toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { fetchAllReferenceValues } from '../../../shared/useReferenceValueOptions'
import { columnRegistryOf } from '../../../shared/grid/columnRegistry'
import { formatDateTime } from '../../../shared/format'
import {
  LANGUAGE_FIELDS,
  buildReferenceFilterFields,
  deriveReferenceView,
  filterReferenceValues,
  referenceRowLanguageErrors,
  referenceRowMatchesQuery,
  type LanguageField,
} from '../referenceData'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'

// KAN-59: the endpoint caps a page at 100 (Settings.pagination_max_limit) —
// `country` alone is ~250 rows, so a single `limit=200` request 422s. This
// admin screen's whole point is "see every value in this list to edit it,"
// so it walks the cursor rather than showing one truncated page, and never
// passes `active` — it manages inactive values too, not just what a
// dropdown would offer.

const GRID_KEY = 'platform.referenceData.values'

export function ReferenceDataPage() {
  const { t, i18n } = useTranslation()
  const { describeError, reloadLabel } = useInlineEditRefusal()
  // KAN-471, KAN-514: the reference lists are the PRD's "Reference lists"
  // row (Platform Administration › Reference data; split from the canonical
  // taxonomy's row) — any role reads, platform staff alone write. Everyone else reads
  // them here and is offered neither «Neuer Wert» nor an inline edit
  // (KAN-430: hide the action, never the data). The API's own gate on the
  // POST and the PATCH stays the authority.
  const canWrite = useCanWrite('reference_lists')
  // A reader is told a language is missing, not that the row cannot be saved.
  const missingTip = canWrite ? t('referenceData.missingTip') : t('referenceData.missingTipReadOnly')
  const queryClient = useQueryClient()
  const [searchParams, patchSearchParams] = useSearchParamsPatch()
  const locale = toSwissLocale((SUPPORTED_LANGUAGES as readonly string[]).includes(i18n.language) ? (i18n.language as SupportedLanguage) : 'de')
  const { density, setDensity } = useUiPreferencesContext()
  const labels = useDataGridLabels()
  const toolbarLabels = useGridToolbarLabels()
  const conditionLabels = useFilterConditionLabels()
  const editorLabels = useFilterEditorLabels()
  const filterPanelLabels = useGridFilterPanelLabels()
  const headingFilterLabels = useHeadingFilterLabels()
  const sortedBy = useGridSortedByLabel()
  const savedViews = useSavedViews(GRID_KEY)
  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: [] })
  // KAN-516 (Anto, 2026-11-13, option C): a reference list is short and the
  // endpoint takes no sort, so the grid sorts in the browser; the sort is in
  // the URL (ADR-056). No sort keeps the list's own order.
  const [sort, setSort] = useSortInUrl(gridPrefs)

  // ADR-056 — the shareable grid state (which list, the filter, the sort)
  // lives in the URL; density / layout are the reader's own ergonomics and
  // stay out.
  const { list } = deriveReferenceView(searchParams)

  const [query, setQuery] = useState(() => deriveReferenceView(searchParams).query)
  const [debouncedQuery] = useDebouncedValue(query, 200)
  // KAN-1589: a cleared box applies at once — a list switch clears it, and the new list must never be narrowed,
  // for the debounce's 200 ms, by the old list's search that the box and the URL no longer hold.
  const appliedQuery = query ? debouncedQuery : ''

  const updateUrl = patchSearchParams

  useEffect(() => {
    updateUrl({ q: appliedQuery || null })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [appliedQuery])

  const queryKey = useMemo(() => ['reference-data', list] as const, [list])
  const { data, isLoading, isError, error, refetch, isRefetching } = useQuery({
    queryKey,
    queryFn: () => fetchAllReferenceValues(list),
  })

  const forbidden = error instanceof ApiError && error.status === 403

  const rows = useMemo(() => data ?? [], [data])
  // KAN-1207 (UIR-04): every column filters, in the browser as the list sorts (ADR-338); the filters are in the URL.
  const filterFields = useMemo(
    () => buildReferenceFilterFields(t, (field) => LANGUAGE_ENDONYMS[LANGUAGE_ORDER[LANGUAGE_FIELDS.indexOf(field)]]),
    [t],
  )
  const filtersParam = searchParams.get('filters')
  // A predicate from the URL or a saved view that this grid does not apply is neither applied nor shown (ADR-102).
  const predicates = useMemo(() => offeredPredicates(parseFiltersParam(filtersParam), filterFields), [filtersParam, filterFields])
  const setPredicates = (next: FilterPredicate[]) => patchSearchParams({ filters: next.length > 0 ? JSON.stringify(next) : null })
  /** A field's one filter (ADR-102) replaced, or dropped with `null`: the view is now the user's own. */
  const setFieldFilter = (fieldId: string, next: FilterPredicate | null) => {
    setPredicates([...predicates.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])
    setAppliedViewId(null)
  }
  const visibleRows = useMemo(() => {
    const found = appliedQuery ? rows.filter((r) => referenceRowMatchesQuery(r, appliedQuery)) : rows
    return filterReferenceValues(found, predicates, filterFields, locale)
  }, [rows, appliedQuery, predicates, filterFields, locale])

  const { mutateAsync: patchLabelAsync } = useMutation({
    mutationFn: (args: { row: ReferenceValueRead; field: LanguageField; value: string }) =>
      api.patch<ReferenceValueRead>(
        `/reference-data/${list}/${args.row.valueCode}`,
        { [args.field]: args.value },
        { 'If-Match': String(args.row.version) },
      ),
    onSuccess: (updated) => {
      queryClient.setQueryData<ReferenceValueRead[]>(queryKey, (prev) =>
        prev ? prev.map((it) => (it.valueCode === updated.valueCode ? updated : it)) : prev,
      )
    },
  })

  // `null` creates a value; a value edits its labels; `undefined` is closed.
  const [dialogValue, setDialogValue] = useState<ReferenceValueRead | null | undefined>(undefined)

  const listOptions = useMemo(() => REFERENCE_LIST_CODES.map((code) => ({ value: code, label: code })), [])

  const columns: GridColumnDef<ReferenceValueRead>[] = useMemo(
    () => [
      {
        id: 'code',
        header: t('referenceData.columns.code'),
        cell: ({ row }) => row.original.valueCode,
        meta: { locked: true, mono: true, width: 160, sortField: 'code', sortValue: (value) => value.valueCode },
      },
      ...LANGUAGE_FIELDS.map(
        (field, index): GridColumnDef<ReferenceValueRead> => ({
          id: field,
          // KAN-343: each language named in itself, whatever the UI language.
          header: LANGUAGE_ENDONYMS[LANGUAGE_ORDER[index]],
          cell: ({ row }) => {
            const value = row.original
            const empty = referenceRowLanguageErrors(value).has(field)
            return canWrite ? (
              <InlineEditField
                value={value[field]}
                isEmpty={empty}
                emptyLabel={t('referenceData.required')}
                // KAN-1113: a button named for the value's code and language.
                editLabel={t('common.editField', { field: `${value.valueCode} · ${LANGUAGE_ENDONYMS[LANGUAGE_ORDER[index]]}` })}
                describeError={describeError}
                isConflict={isStaleVersion}
                onReload={() => void refetch()}
                reloadLabel={reloadLabel}
                onSave={async (raw) => {
                  await patchLabelAsync({ row: value, field, value: raw })
                }}
              />
            ) : (
              // The kit's InlineEditField display, without its edit affordance.
              <Text span size="sm" fs={empty ? 'italic' : undefined} c={empty ? slate[3] : undefined}>
                {empty ? t('referenceData.required') : value[field]}
              </Text>
            )
          },
          meta: { sortField: field, sortValue: (value) => value[field] },
        }),
      ),
      {
        id: 'status',
        header: '',
        cell: ({ row }) =>
          referenceRowLanguageErrors(row.original).size > 0 ? (
            // ADR-377 (7), KAN-1304: calm cells — the missing language is said in words in the
            // warning colour, in the row's own status cell; the row itself is never tinted.
            <Tooltip label={missingTip} position="left" withArrow>
              <Text span size="sm" c={semantic.warning.text}>
                {t('referenceData.missingShort')}
              </Text>
            </Tooltip>
          ) : (
            <Check size={16} color={semantic.success.text} aria-hidden="true" />
          ),
        meta: {
          width: 150,
          columnLabel: t('referenceData.columns.status'),
          sortField: 'status',
          sortValue: (value) => referenceRowLanguageErrors(value).size,
        },
      },
      {
        id: 'active',
        header: t('referenceData.columns.active'),
        cell: ({ row }) => (row.original.active ? t('common.yes') : t('common.no')),
        meta: { defaultVisible: false, sortField: 'active', sortValue: (value) => value.active },
      },
      {
        id: 'sortOrder',
        header: t('referenceData.columns.sortOrder'),
        cell: ({ row }) => row.original.sortOrder,
        meta: { align: 'right', defaultVisible: false, sortField: 'sortOrder', sortValue: (value) => value.sortOrder },
      },
      {
        id: 'createdAt',
        header: t('referenceData.columns.createdAt'),
        cell: ({ row }) => formatDateTime(row.original.createdAt, locale),
        meta: { align: 'right', defaultVisible: false, sortField: 'createdAt', sortValue: (value) => value.createdAt },
      },
      {
        id: 'updatedAt',
        header: t('referenceData.columns.updatedAt'),
        cell: ({ row }) => formatDateTime(row.original.updatedAt, locale),
        meta: { align: 'right', defaultVisible: false, sortField: 'updatedAt', sortValue: (value) => value.updatedAt },
      },
    ],
    [t, canWrite, describeError, reloadLabel, refetch, patchLabelAsync, missingTip, locale],
  )
  const columnRegistry = useMemo(() => columnRegistryOf(columns), [columns])
  const columnLayout = useMemo(() => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry), [gridPrefs.columnLayout, columnRegistry])
  const gridRows = useMemo(() => sortRowsInBrowser(visibleRows, sort, columns, locale), [visibleRows, sort, columns, locale])

  // The toolbar line (ADR-377 (1)): one standard view, «Alle», with the values the chosen list holds; the
  // user's own views follow (KAN-1284), one the grid narrowed no tab's (ADR-102). The list picker stays above
  // the grid: it chooses the data, not a view of it.
  const applyView = (view: SavedView) => {
    setAppliedViewId(view.id)
    if (view.snapshot.sort) setSort(view.snapshot.sort)
    if (view.snapshot.columnLayout) gridPrefs.setColumnLayout(view.snapshot.columnLayout)
    setPredicates(view.snapshot.filters ?? [])
  }
  const appliedView = savedViews.views.find((v) => v.id === appliedViewId)
  const ownViewId =
    appliedView && offeredPredicates(appliedView.snapshot.filters ?? [], filterFields).length === (appliedView.snapshot.filters ?? []).length
      ? appliedView.id
      : null
  const toolbarViews: GridToolbarView[] = [
    { id: 'all', label: t('referenceData.views.all'), count: data ? rows.length : null },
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
  /** The one filter editor (ADR-377 (2)) for a field, as a heading's sign and «Filter» open it. */
  const renderEditor = (fieldId: string, nav: { onClose: () => void; onBack?: () => void }) => {
    const field = filterFields.find((f) => f.id === fieldId)
    if (!field) return null
    const isShown = !columnLayout.hidden.includes(fieldId) && columns.some((c) => c.id === fieldId)
    const entry = columnRegistry.find((e) => e.id === fieldId)
    return (
      <FilterEditor
        field={field}
        predicate={predicates.find((p) => p.fieldId === fieldId)}
        onChange={(next) => setFieldFilter(fieldId, next)}
        sort={isShown ? { direction: sort[0]?.field === fieldId ? sort[0].direction : null, onSort: (direction) => setSort([{ field: fieldId, direction }]) } : undefined}
        onHide={
          isShown && entry && !entry.locked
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
      activeViewId={appliedViewId ? ownViewId : predicates.length === 0 ? 'all' : null}
      onSelectView={selectView}
      ownViews={{
        onSave: (name) => setAppliedViewId(savedViews.saveView(name, { sort, columnLayout: gridPrefs.columnLayout ?? undefined, filters: predicates })),
        onSetDefault: savedViews.setDefaultView,
        onDelete: (id) => {
          savedViews.deleteView(id)
          if (appliedViewId === id) setAppliedViewId(null)
        },
      }}
      search={{ value: query, onChange: setQuery, placeholder: t('referenceData.list.searchPlaceholder') }}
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
      labels={toolbarLabels}
    />
  )

  // ADR-061: the one definition of what can be done to a value — its labels,
  // for platform staff (KAN-430: a reader is offered no action, so no menu).
  const rowMenu = (value: ReferenceValueRead): RowMenuGroups => ({
    edit: [{ label: t('referenceData.edit.action'), icon: <Pencil size={16} />, onClick: () => setDialogValue(value), shortcut: 'edit' }],
  })

  return (
    <Stack gap="lg">
      <Group justify="space-between" align="flex-start">
        <Text c="dimmed" size="sm" style={{ flex: '1 1 0' }}>
          {t('referenceData.subtitle')}
        </Text>
        {/* KAN-515: who maintains the lists, in the UI language — never a role code. */}
        <Badge color="grape" variant="light" leftSection={<ShieldCheck size={14} />}>
          {t('referenceData.maintainedBy')}
        </Badge>
      </Group>

      {forbidden && (
        <Alert color="yellow" icon={<ShieldCheck size={16} />} title={t('referenceData.forbidden.title')}>
          {t('referenceData.forbidden.body')}
        </Alert>
      )}

      {/* ── Card 1: the reference list ──────────────────────────────── */}
      <Card withBorder padding="lg" radius="md">
        <Stack gap="md">
          <Group gap="sm" wrap="nowrap" align="flex-start">
            <Languages size={18} />
            <Stack gap={2} style={{ flex: 1 }}>
              <Text fw={600}>{t('referenceData.list.title', { code: list })}</Text>
              <Text c="dimmed" size="sm">
                {t('referenceData.list.help')}
              </Text>
            </Stack>
          </Group>

          <Group gap="sm" wrap="wrap">
            <Select
              aria-label={t('referenceData.list.pickLabel')}
              data={listOptions}
              value={list}
              onChange={(value) => {
                if (!value) return
                // KAN-1589: a search is typed for one list's values, so a switch clears it in the box
                // and in the URL together (ADR-056: the URL holds what the list shows). The filters stay:
                // «Sprache fehlt» is useful on every list.
                setQuery('')
                updateUrl({ list: value, q: null })
              }}
              searchable
              w={260}
            />
            <Group gap="sm" ml="auto">
              {!canWrite && (
                <Text c="dimmed" size="sm">
                  {t('referenceData.readOnly')}
                </Text>
              )}
              {canWrite && (
                <PrimaryActionButton onClick={() => setDialogValue(null)}>{t('referenceData.create.trigger')}</PrimaryActionButton>
              )}
            </Group>
          </Group>

          {isError && !forbidden && (
            <Alert color="red" title={t('referenceData.loadError')}>
              <Button size="xs" variant="default" mt="xs" onClick={() => void refetch()}>
                {t('common.retry')}
              </Button>
            </Alert>
          )}

          <DataGrid<ReferenceValueRead>
            ariaLabel={t('referenceData.gridLabel')}
            columns={columns}
            rows={gridRows}
            getRowId={(value) => value.valueCode}
            sort={sort}
            onSortChange={setSort}
            density={density}
            loading={isLoading}
            fetchingNextPage={false}
            hasNextPage={false}
            onLoadMore={() => {}}
            total={gridRows.length}
            totalIsEstimate={false}
            isFiltered={Boolean(appliedQuery) || predicates.length > 0}
            labels={{ ...labels, sortedBy }}
            toolbar={toolbar}
            headingFilters={{
              columnIds: new Set(filterFields.map((f) => f.id)),
              filteredIds: new Set(predicates.map((p) => p.fieldId)),
              renderEditor: (columnId, onClose) => renderEditor(columnId, { onClose }),
              labels: headingFilterLabels,
            }}
            emptyState={{ icon: <Languages size={24} />, title: t('referenceData.empty'), description: '' }}
            emptyFilteredState={{ icon: <Languages size={24} />, title: t('referenceData.emptyFiltered'), description: '' }}
            rowActions={canWrite ? rowMenu : undefined}
            columnLayout={columnLayout}
            onColumnLayoutChange={gridPrefs.setColumnLayout}
          />
        </Stack>
      </Card>

      {/* The mapping-gap queue moved to /catalogue?tab=mapping-gaps in C-B
          (KAN-40) — catalogue owns provider-code mapping, this screen owns
          canonical-vocabulary editing. */}

      {canWrite && (
        <ValueDialog
          opened={dialogValue !== undefined}
          editing={dialogValue ?? null}
          listCode={list}
          onClose={() => setDialogValue(undefined)}
          onStale={async () => {
            // A stale If-Match: read the list again and carry on from the value as it is now —
            // the dialog keeps what the user typed, and the next Save sends the fresh version.
            const fresh = (await refetch()).data?.find((it) => it.valueCode === dialogValue?.valueCode)
            if (fresh) setDialogValue(fresh)
          }}
          onSaved={(updated) => {
            setDialogValue((open) => (open === dialogValue ? undefined : open))
            if (updated) {
              queryClient.setQueryData<ReferenceValueRead[]>(queryKey, (prev) =>
                prev ? prev.map((it) => (it.valueCode === updated.valueCode ? updated : it)) : prev,
              )
            } else void queryClient.invalidateQueries({ queryKey })
          }}
        />
      )}
    </Stack>
  )
}

/* Create and edit are a DIALOG (UI spec — Forms). Submit is disabled ONLY
   while the request is in flight — never for incompleteness; the server's
   422 comes back and is shown field by field. Editing (KAN-516, the row
   menu's «Bezeichnungen bearbeiten») shows the value code read-only and
   sends only the labels that changed, with If-Match on the value's version. */
function ValueDialog({
  opened,
  editing,
  listCode,
  onClose,
  onStale,
  onSaved,
}: {
  opened: boolean
  editing: ReferenceValueRead | null
  listCode: ReferenceListCode
  onClose: () => void
  /** A stale If-Match on an edit: the page reads the value again. */
  onStale: () => void | Promise<void>
  /** The edited value, or `null` after a create (the list is read again). */
  onSaved: (updated: ReferenceValueRead | null) => void
}) {
  const { t } = useTranslation()
  const empty = { valueCode: '', labelDe: '', labelFr: '', labelIt: '', labelEn: '' }
  const [form, setForm] = useState(empty)
  const [submitting, setSubmitting] = useState(false)
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({})
  const [formError, setFormError] = useState<string | null>(null)
  // KAN-119: a retried submit carries the same key, so the server replays the
  // first create instead of making a second value; reopening starts afresh.
  const idempotency = useIdempotencyKey()

  useEffect(() => {
    if (opened) {
      setForm(
        editing
          ? { valueCode: editing.valueCode, labelDe: editing.labelDe, labelFr: editing.labelFr, labelIt: editing.labelIt, labelEn: editing.labelEn }
          : empty,
      )
      setFieldErrors({})
      setFormError(null)
      idempotency.renew()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opened])

  const submit = async () => {
    setSubmitting(true)
    setFieldErrors({})
    setFormError(null)
    try {
      if (editing) {
        const changed = Object.fromEntries(LANGUAGE_FIELDS.filter((field) => form[field] !== editing[field]).map((field) => [field, form[field]]))
        if (Object.keys(changed).length === 0) {
          onClose()
          return
        }
        const updated = await api.patch<ReferenceValueRead>(`/reference-data/${listCode}/${editing.valueCode}`, changed, {
          'If-Match': String(editing.version),
        })
        onSaved(updated)
      } else {
        await api.post(`/reference-data/${listCode}`, { ...form }, idempotency.headers())
        idempotency.renew()
        onSaved(null)
      }
    } catch (err) {
      // KAN-437: said in the UI language — a schema 422 marks the field it
      // names, a value code the list already holds is a 409 naming it, a
      // stale If-Match is said as such.
      const field = err instanceof ApiError && err.status === 422 ? refusedField(err) : null
      if (field && field in empty) setFieldErrors({ [field]: t('referenceData.create.invalidField') })
      else if (!editing && err instanceof ApiError && err.status === 409 && typeof err.details?.valueCode === 'string') {
        setFormError(t('referenceData.create.duplicate', { valueCode: err.details.valueCode }))
      } else setFormError(apiRefusalText(t, err, editing ? 'referenceData.edit.error' : 'referenceData.create.error'))
      if (editing && isStaleVersion(err)) await onStale()
    } finally {
      setSubmitting(false)
    }
  }

  // Read the value now: React runs a queued updater later, after the event
  // has cleared currentTarget (fast typing crashed the dialog).
  const set = (key: keyof typeof form) => (e: ChangeEvent<HTMLInputElement>) => {
    const value = e.currentTarget.value
    setForm((f) => ({ ...f, [key]: value }))
  }

  return (
    <FormDialog
      opened={opened}
      onClose={onClose}
      title={editing ? t('referenceData.edit.title', { valueCode: editing.valueCode, code: listCode }) : t('referenceData.create.title', { code: listCode })}
      submitLabel={editing ? t('referenceData.edit.submit') : t('referenceData.create.submit')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      onSubmit={() => void submit()}
    >
      <Stack gap="sm">
        {formError && (
          <Alert color="red" variant="light">
            {formError}
          </Alert>
        )}
        <TextInput
          label={t('referenceData.columns.code')}
          placeholder="mild_hybrid"
          value={form.valueCode}
          onChange={set('valueCode')}
          error={fieldErrors.valueCode}
          data-autofocus={editing ? undefined : true}
          readOnly={editing !== null}
          required
        />
        <TextInput
          label={LANGUAGE_ENDONYMS.de}
          value={form.labelDe}
          onChange={set('labelDe')}
          error={fieldErrors.labelDe}
          data-autofocus={editing ? true : undefined}
          required
        />
        <TextInput label={LANGUAGE_ENDONYMS.fr} value={form.labelFr} onChange={set('labelFr')} error={fieldErrors.labelFr} required />
        <TextInput label={LANGUAGE_ENDONYMS.it} value={form.labelIt} onChange={set('labelIt')} error={fieldErrors.labelIt} required />
        <TextInput label={LANGUAGE_ENDONYMS.en} value={form.labelEn} onChange={set('labelEn')} error={fieldErrors.labelEn} required />
        <Text c="dimmed" size="xs">
          {t('referenceData.create.allLanguagesHint')}
        </Text>
      </Stack>
    </FormDialog>
  )
}
