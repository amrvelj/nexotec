import { useMemo, useState } from 'react'
import { Alert, Button, Group, Select, Stack, Text, TextInput, Title } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { LifeBuoy, Search, ShieldCheck } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  Badge,
  DataGrid,
  defaultColumnLayout,
  FilterEditor,
  type FilterPredicate,
  GridFilterPanel,
  gridFilterChips,
  GridToolbar,
  type GridToolbarView,
  offeredPredicates,
  type SavedView,
  sortRowsInBrowser,
  toggleColumnVisibility,
  useSetBreadcrumb,
  type GridColumnDef,
} from '@nexotec/ui-kit'
import { api, ApiError } from '../api/client'
import type { DealershipPage, RecoveryResult, RecoveryUserRead } from '../api/types'
import { fetchEveryPage } from '../api/fetchEveryPage'
import { buildRecoveryFilterFields, filterRecoveryUsers, RECOVERY_ROLE_RANK, recoveryLockout, recoveryRole, recoveryStatusRank } from '../components/recovery/recoveryFilters'
import { useGridToolbarLabels } from '../hooks/useGridToolbarLabels'
import { useFilterEditorLabels } from '../hooks/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../hooks/useGridFilterLabels'
import { useViewsAndFiltersLabels } from '../hooks/useViewsAndFiltersLabels'
import { useSavedViews } from '../hooks/useSavedViews'
import { useGridPreferences } from '../hooks/useGridPreferences'
import { useSortInUrl } from '../hooks/useSortInUrl'
import { columnRegistryOf } from '../utils/columnRegistry'
import { parseFiltersParam } from '../shared/filtersParam'
import { useAuth } from '../auth/AuthContext'
import { RecoveryReasonDialog } from '../components/recovery/RecoveryReasonDialog'
import { buildRecoveryRowMenu, type RecoveryChoice } from '../components/recovery/recoveryRowMenu'
import { useUiPreferencesContext } from '../hooks/UiPreferencesContext'
import { toSwissLocale, type SupportedLanguage } from '../i18n'
import { displayUserStatus, userDisplayName, userStatusLabel, userStatusTone } from '../userOptions'
import { formatDateTime, formatNumber } from '../utils/format'
import { useDataGridLabels } from '../hooks/useDataGridLabels'
import { useMissingFields } from '../shared/useMissingFields'
import { useSearchParamsPatch } from '../shared/useSearchParamsPatch'

const RECOVERY_KEY = ['platform', 'recovery', 'users'] as const
const GRID_KEY = 'platform.recovery.users'

/** Every Betrieb, page by page (the cursor list caps a page at 100). */
async function allDealerships(): Promise<DealershipPage['items']> {
  const items: DealershipPage['items'] = []
  let cursor: string | null = null
  do {
    const page: DealershipPage = await api.get<DealershipPage>(`/dealerships?limit=100${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`)
    items.push(...page.items)
    cursor = page.nextCursor ?? null
  } while (cursor)
  return items
}

/**
 * KAN-202 — Administration › Account recovery (Authentication & Identity
 * FR-AU-25…27, D-A-16). Platform staff find the account they were asked
 * about — by its exact e-mail address or by Betrieb — and act on it from the
 * row menu, each action with a stated reason the Betrieb's manager will read.
 * The API is the control: anyone but staff with a second factor in the
 * session gets a 403, said on screen (A-RULE-7); its entry is in the «Nexotec» group, platform staff's only (KAN-910, D-A-45). The search and the sort live in the URL (ADR-056).
 *
 * KAN-1207 (UIR-04): a search's result — one address, or one Betrieb's users — is read whole and sorts and filters
 * in the browser (ADR-158, ADR-338), so every column does both; the result is on the toolbar line: «Alle» and the
 * user's own views, «Filter», «Ansicht», refresh. The search form above stays the way in (no toolbar search: the
 * endpoint finds an exact address or a Betrieb, never free text).
 */
export function AccountRecoveryPage() {
  const { t, i18n } = useTranslation()
  const dataGridLabels = useDataGridLabels()
  const toolbarLabels = useGridToolbarLabels()
  const conditionLabels = useViewsAndFiltersLabels().filters
  const editorLabels = useFilterEditorLabels()
  const filterPanelLabels = useGridFilterPanelLabels()
  const headingFilterLabels = useHeadingFilterLabels()
  const sortedBy = useGridSortedByLabel()
  const savedViews = useSavedViews(GRID_KEY)
  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: [{ field: 'name', direction: 'asc' }] })
  const [sort, setSort] = useSortInUrl(gridPrefs, 'sort')
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  useSetBreadcrumb([t('shell.nav.administration'), t('shell.nav.accountRecovery')])
  const { user: me } = useAuth()
  const { density, setDensity } = useUiPreferencesContext()
  const [searchParams, patchSearchParams] = useSearchParamsPatch()
  const email = searchParams.get('email') ?? ''
  const dealershipId = searchParams.get('dealershipId') ?? ''
  const [emailDraft, setEmailDraft] = useState(email)
  const [dealershipDraft, setDealershipDraft] = useState<string | null>(dealershipId || null)
  const [acting, setActing] = useState<{ user: RecoveryUserRead; choice: RecoveryChoice } | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const searching = email.length > 0 || dealershipId.length > 0
  // The whole result, page by page (at most EVERY_PAGE_MAX_PAGES): it sorts and filters in the browser.
  const results = useQuery({
    queryKey: [...RECOVERY_KEY, email, dealershipId],
    queryFn: () => {
      const params = new URLSearchParams()
      if (email) params.set('email', email)
      if (dealershipId) params.set('dealershipId', dealershipId)
      return fetchEveryPage<RecoveryUserRead>(`/platform/users?${params.toString()}`)
    },
    enabled: searching,
    retry: false,
  })
  const dealerships = useQuery({
    queryKey: ['platform', 'recovery', 'dealerships'],
    queryFn: allDealerships,
    retry: false,
  })
  const forbidden =
    (results.error instanceof ApiError && results.error.status === 403) ||
    (dealerships.error instanceof ApiError && dealerships.error.status === 403)

  // KAN-873 — «Suchen» with neither an e-mail address nor a Betrieb says so and searches nothing.
  const missing = useMissingFields({
    criteria: !emailDraft.trim() && !dealershipDraft ? t('recovery.search.criteriaMissing') : undefined,
  })
  const runSearch = () => {
    if (!missing.guard()) return
    setNotice(null)
    // A new search starts unfiltered: a filter kept from the last result could hide the account asked about.
    patchSearchParams({ email: emailDraft.trim() || null, dealershipId: dealershipDraft || null, filters: null })
    setAppliedViewId(null)
  }

  const dealershipOptions = useMemo(
    () => (dealerships.data ?? []).map((d) => ({ value: d.id, label: d.tradeName || d.legalName })),
    [dealerships.data],
  )
  const allRows = useMemo(() => results.data?.items ?? [], [results.data])

  const columns: GridColumnDef<RecoveryUserRead>[] = useMemo(
    () => [
      {
        id: 'name',
        header: t('recovery.columns.name'),
        cell: ({ row }) => userDisplayName(row.original),
        meta: {
          pinned: 'left', locked: true, width: 320, secondary: (row) => row.email,
          sortField: 'name', sortValue: (row) => `${row.lastName} ${row.firstName}`,
        },
      },
      {
        id: 'betrieb',
        header: t('recovery.columns.betrieb'),
        cell: ({ row }) => row.original.dealershipName || '—',
        // Wide enough for a Betrieb's name; a longer one ends in «…» and names itself on hover (KAN-1207).
        meta: { width: 180, sortField: 'betrieb', sortValue: (row) => row.dealershipName ?? '' },
      },
      {
        id: 'status',
        header: t('recovery.columns.status'),
        cell: ({ row }) => {
          const status = displayUserStatus(row.original.status, null)
          return (
            <Badge tone={userStatusTone(status)} dot>
              {userStatusLabel(t, status)}
            </Badge>
          )
        },
        meta: { sortField: 'status', sortValue: (row) => recoveryStatusRank(row.status) },
      },
      {
        id: 'roles',
        header: t('recovery.columns.roles'),
        cell: ({ row }) => (
          <Group gap={4}>
            {row.original.isDealerManager && <Badge tone="purple">{t('usersAdmin.managerBadge')}</Badge>}
            {row.original.isPlatformStaff && <Badge tone="informational">{t('recovery.staffBadge')}</Badge>}
            {!row.original.isDealerManager && !row.original.isPlatformStaff && '—'}
          </Group>
        ),
        meta: { sortField: 'roles', sortValue: (row) => RECOVERY_ROLE_RANK[recoveryRole(row)] },
      },
      {
        id: 'lockout',
        header: t('recovery.columns.lockout'),
        cell: ({ row }) =>
          row.original.lockedUntil
            ? t('recovery.lockedUntil', { when: formatDateTime(row.original.lockedUntil, locale) })
            : row.original.failedLoginAttempts > 0
              ? t('recovery.failedAttempts', { count: row.original.failedLoginAttempts })
              : '—',
        // Locked first, then by failed attempts.
        meta: { width: 230, sortField: 'lockout', sortValue: (row) => (recoveryLockout(row) === 'locked' ? 100000 : row.failedLoginAttempts) },
      },
      {
        id: 'password',
        header: t('recovery.columns.password'),
        cell: ({ row }) => (row.original.hasPassword ? t('recovery.passwordSet') : t('recovery.passwordNone')),
        // The last three join as the width allows (ADR-377 (6)): the second factor first, then the sessions, the password.
        meta: { auto: 3, width: 160, sortField: 'password', sortValue: (row) => (row.hasPassword ? 1 : 0) },
      },
      {
        id: 'mfa',
        header: t('recovery.columns.mfa'),
        cell: ({ row }) => (row.original.mfaEnrolled ? t('recovery.mfaEnrolled') : t('recovery.mfaNone')),
        meta: { auto: 1, width: 140, sortField: 'mfa', sortValue: (row) => (row.mfaEnrolled ? 1 : 0) },
      },
      {
        id: 'sessions',
        header: t('recovery.columns.sessions'),
        cell: ({ row }) => formatNumber(row.original.openSessions),
        meta: { auto: 2, width: 150, align: 'right', sortField: 'sessions', sortValue: (row) => row.openSessions },
      },
    ],
    [t, locale],
  )

  const columnRegistry = useMemo(() => columnRegistryOf(columns), [columns])
  const columnLayout = useMemo(() => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry), [gridPrefs.columnLayout, columnRegistry])

  // KAN-1207: every column filters, in the browser as the result sorts (ADR-338); the filters are in the URL.
  const filterFields = useMemo(() => buildRecoveryFilterFields(t), [t])
  const filtersParam = searchParams.get('filters')
  // A predicate from the URL or a saved view that this grid does not apply is neither applied nor shown (ADR-102).
  const predicates = useMemo(() => offeredPredicates(parseFiltersParam(filtersParam), filterFields), [filtersParam, filterFields])
  const setPredicates = (next: FilterPredicate[]) => patchSearchParams({ filters: next.length > 0 ? JSON.stringify(next) : null })
  /** A field's one filter (ADR-102) replaced, or dropped with `null`: the view is now the user's own. */
  const setFieldFilter = (fieldId: string, next: FilterPredicate | null) => {
    setPredicates([...predicates.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])
    setAppliedViewId(null)
  }
  const filtered = useMemo(() => filterRecoveryUsers(allRows, predicates, filterFields, locale), [allRows, predicates, filterFields, locale])
  const rows = useMemo(() => sortRowsInBrowser(filtered, sort, columns, locale), [filtered, sort, columns, locale])

  // The toolbar line (ADR-377 (1)): one standard view, «Alle», with the whole result; the user's own views follow
  // (KAN-1284), one the grid narrowed no tab's (ADR-102).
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
    { id: 'all', label: t('recovery.views.all'), count: results.data ? allRows.length : null },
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
  const clearFilters = () => {
    setPredicates([])
    setAppliedViewId(null)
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
      filter={{
        count: predicates.length,
        chips: gridFilterChips(predicates, filterFields, conditionLabels, (fieldId) => setFieldFilter(fieldId, null)),
        onClearAll: clearFilters,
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
      onRefresh={() => void results.refetch()}
      refreshing={results.isRefetching}
      labels={toolbarLabels}
    />
  )

  const onDone = (result: RecoveryResult) => {
    const name = acting ? userDisplayName(acting.user) : ''
    setNotice(t(`recovery.actions.${result.action}.done`, { name }))
    setActing(null)
    void results.refetch()
  }

  return (
    <Stack gap="md">
      <Title order={2}>{t('recovery.title')}</Title>
      <Text size="sm" c="dimmed">
        {t('recovery.intro')}
      </Text>

      {forbidden && (
        <Alert color="yellow" icon={<ShieldCheck size={16} />} title={t('recovery.forbidden.title')}>
          {t('recovery.forbidden.body')}
        </Alert>
      )}
      {notice && (
        <Alert color="green" role="status" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setNotice(null)}>
          {notice}
        </Alert>
      )}

      <form
        onSubmit={(e) => {
          e.preventDefault()
          runSearch()
        }}
      >
        <Group align="flex-end" gap="sm">
          <TextInput
            label={t('recovery.search.email')}
            placeholder={t('recovery.search.emailPlaceholder')}
            value={emailDraft}
            onChange={(e) => setEmailDraft(e.currentTarget.value)}
            error={missing.error('criteria')}
            type="email"
            w={320}
          />
          <Select
            label={t('recovery.search.betrieb')}
            placeholder={t('recovery.search.betriebPlaceholder')}
            data={dealershipOptions}
            value={dealershipDraft}
            onChange={setDealershipDraft}
            searchable
            clearable
            nothingFoundMessage={t('recovery.search.noBetrieb')}
            w={320}
          />
          <Button type="submit" leftSection={<Search size={16} />}>
            {t('recovery.search.submit')}
          </Button>
        </Group>
      </form>

      {searching && (
        <DataGrid<RecoveryUserRead>
          columns={columns}
          rows={rows}
          getRowId={(row) => row.id}
          sort={sort}
          onSortChange={setSort}
          density={density}
          loading={results.isPending}
          fetchingNextPage={false}
          hasNextPage={false}
          onLoadMore={() => {}}
          error={results.isError && !forbidden ? t('recovery.loadError') : null}
          onRetry={() => void results.refetch()}
          total={rows.length}
          totalIsEstimate={false}
          isFiltered={predicates.length > 0}
          rowActions={(row) =>
            buildRecoveryRowMenu(t, row, (choice) => setActing({ user: row, choice }), { isSelf: row.id === me?.id })
          }
          labels={{ ...dataGridLabels, sortedBy }}
          toolbar={toolbar}
          headingFilters={{
            columnIds: new Set(filterFields.map((f) => f.id)),
            filteredIds: new Set(predicates.map((p) => p.fieldId)),
            renderEditor: (columnId, onClose) => renderEditor(columnId, { onClose }),
            labels: headingFilterLabels,
          }}
          columnLayout={columnLayout}
          onColumnLayoutChange={gridPrefs.setColumnLayout}
          emptyState={{
            icon: <LifeBuoy size={24} />,
            title: t('recovery.empty.title'),
            description: t('recovery.empty.description'),
          }}
          emptyFilteredState={{
            icon: <LifeBuoy size={24} />,
            title: t('recovery.emptyFiltered.title'),
            description: t('recovery.emptyFiltered.description'),
            action: (
              <Button variant="default" onClick={clearFilters}>
                {t('recovery.emptyFiltered.action')}
              </Button>
            ),
          }}
        />
      )}

      <RecoveryReasonDialog
        opened={acting !== null}
        onClose={() => setActing(null)}
        user={acting?.user ?? null}
        choice={acting?.choice ?? null}
        onDone={onDone}
      />
    </Stack>
  )
}
