import { useMemo, useState } from 'react'
import { Alert, Button, Group, Stack, Text, TextInput, Textarea, Title } from '@mantine/core'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Headset, ShieldCheck, ShieldUser, UserMinus, UserPlus } from 'lucide-react'
import {
  PageTitle,
  Badge,
  DataGrid,
  defaultColumnLayout,
  FilterEditor,
  type FilterPredicate,
  FormDialog,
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
  type RowMenuGroups,
} from '@nexotec/ui-kit'
import { api, ApiError } from '../../../api/client'
import { fetchEveryPage } from '../../../api/fetchEveryPage'
import type { PlatformStaffEntry, PlatformStaffRevoked } from '../../../api/types'
import { buildStaffFilterFields, filterStaff, staffFullName, staffHomeSortValue, staffStatusRank } from '../components/supportSessions/staffFilters'
import { closeOnly } from '../../../shared/closeOnly'
import { useGridToolbarLabels } from '../../../shared/grid/useGridToolbarLabels'
import { useFilterEditorLabels } from '../../../shared/grid/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../../../shared/grid/useGridFilterLabels'
import { useFilterConditionLabels } from '../../../shared/grid/useFilterConditionLabels'
import { useSavedViews } from '../../../shared/grid/useSavedViews'
import { parseFiltersParam } from '../../../shared/grid/filtersParam'
import { useAuth } from '../../../auth/AuthContext'
import { SupportSessionLogGrid } from '../components/supportSessions/SupportSessionLogGrid'
import { useDataGridLabels } from '../../../shared/grid/useDataGridLabels'
import { useGridPreferences } from '../../../shared/grid/useGridPreferences'
import { useSortInUrl } from '../../../shared/grid/useSortInUrl'
import { useUiPreferencesContext } from '../../../shared/UiPreferencesContext'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { useMissingFields } from '../../../shared/useMissingFields'
import { columnRegistryOf } from '../../../shared/grid/columnRegistry'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'

const STAFF_KEY = ['platform', 'staff'] as const
const GRID_KEY = 'platformStaff'
/** The staff list's filters in the URL — its own key: the support-session log below keeps `sessionFilters`. */
const STAFF_FILTERS_PARAM = 'staffFilters'

const fullName = staffFullName

/**
 * KAN-221 PR-6 — Nexotec › Plattform-Benutzer (FR-A-15, D-A-05;
 * ADR-188): Nexotec staff with their second factor and running support
 * session, «Zugang erteilen» (a new account in the platform tenant, invited by
 * e-mail) and «Zugang entziehen» (with a reason); below, the support-session
 * log of every Betrieb, or of the staff member picked. Staff-only at the API,
 * grant and revoke with a second factor; its entry is in the «Nexotec» group, platform staff's only (KAN-910, D-A-45).
 *
 * KAN-1207 (UIR-04): the staff list is read whole and sorts and filters in the browser (ADR-158, ADR-338), so every
 * column does both; it is on the toolbar line: «Alle» and the user's own views, «Filter», «Ansicht», refresh (no
 * search: the endpoint does not search, ADR-418). The log below keeps its own toolbar and URL keys.
 */
export function PlatformUsersPage() {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  useSetBreadcrumb([t('shell.productName'), t('shell.nav.platformUsers')])
  const { user } = useAuth()
  const labels = useDataGridLabels()
  const toolbarLabels = useGridToolbarLabels()
  const conditionLabels = useFilterConditionLabels()
  const editorLabels = useFilterEditorLabels()
  const filterPanelLabels = useGridFilterPanelLabels()
  const headingFilterLabels = useHeadingFilterLabels()
  const sortedBy = useGridSortedByLabel()
  const savedViews = useSavedViews(GRID_KEY)
  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  const { density, setDensity } = useUiPreferencesContext()
  const queryClient = useQueryClient()
  const [searchParams, patchSearchParams] = useSearchParamsPatch()
  const staffUserId = searchParams.get('staffUserId') ?? ''
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: [{ field: 'name', direction: 'asc' }] })
  const [sort, setSort] = useSortInUrl(gridPrefs, 'platformStaffSort')
  const [granting, setGranting] = useState<object | null>(null) // one object for each opening
  const [draft, setDraft] = useState({ firstName: '', lastName: '', email: '' })
  const [revoking, setRevoking] = useState<PlatformStaffEntry | null>(null)
  const [reason, setReason] = useState('')
  const [notice, setNotice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  // KAN-1782: a refusal is read in the dialog that was sent, which stays open with what was typed; on the page
  // (`error`) only once that dialog was left.
  const [refusal, setRefusal] = useState<string | null>(null)

  // Every holder, page by page (at most EVERY_PAGE_MAX_PAGES) — a short list (a handful of staff).
  const staff = useQuery({
    queryKey: STAFF_KEY,
    queryFn: async () => (await fetchEveryPage<PlatformStaffEntry>('/platform/staff')).items,
    retry: false,
  })
  const forbidden = staff.error instanceof ApiError && staff.error.status === 403
  const reread = () => queryClient.invalidateQueries({ queryKey: STAFF_KEY })
  const refresh = () => void reread()

  const grant = useMutation({
    mutationFn: (_opening: object) =>
      api.post<PlatformStaffEntry>('/platform/staff', {
        firstName: draft.firstName.trim(),
        lastName: draft.lastName.trim(),
        email: draft.email.trim(),
      }),
    onMutate: () => setRefusal(null),
    onSuccess: (entry, opening) => {
      setGranting(closeOnly(opening))
      // What is typed for somebody else since stays (KAN-1719).
      if (granting === null || granting === opening) setDraft({ firstName: '', lastName: '', email: '' })
      setError(null)
      setNotice(t('supportSessions.staff.grantDialog.done', { email: entry.email }))
      refresh()
    },
    onError: (err, opening) => (granting === opening ? setRefusal : setError)(apiRefusalText(t, err, 'supportSessions.staff.grantDialog.error')),
  })
  const revoke = useMutation({
    mutationFn: (entry: PlatformStaffEntry) =>
      api.post<PlatformStaffRevoked>(`/platform/staff/${entry.id}/revoke`, { reason: reason.trim() }, { 'If-Match': String(entry.version) }),
    onMutate: () => setRefusal(null),
    onSuccess: (_result, entry) => {
      setRevoking(closeOnly(entry))
      setError(null)
      setNotice(t('supportSessions.staff.revokeDialog.done', { name: fullName(entry) }))
      refresh()
    },
    onError: async (err, entry) => {
      const shown = revoking === entry ? setRefusal : setError
      shown(apiRefusalText(t, err, 'supportSessions.staff.revokeDialog.error'))
      // The dialog goes on from the holder as re-read: what it says is what the next «entziehen» sends.
      await reread()
      const now = queryClient.getQueryData<PlatformStaffEntry[]>(STAFF_KEY)?.find((row) => row.id === entry.id)
      setRevoking((open) => (open === entry && now ? now : open))
    },
  })

  const columns: GridColumnDef<PlatformStaffEntry>[] = useMemo(
    () => [
      {
        id: 'name',
        header: t('supportSessions.staff.columns.name'),
        cell: ({ row }) => fullName(row.original),
        meta: { pinned: 'left', locked: true, width: 200, sortField: 'name', sortValue: (row) => fullName(row) },
      },
      {
        id: 'email',
        header: t('supportSessions.staff.columns.email'),
        cell: ({ row }) => row.original.email,
        meta: { width: 240, sortField: 'email', sortValue: (row) => row.email },
      },
      {
        id: 'status',
        header: t('supportSessions.staff.columns.status'),
        cell: ({ row }) => (
          <Badge tone={row.original.status === 'active' ? 'success' : 'slate'} dot>
            {t(`usersAdmin.status.${row.original.status}`)}
          </Badge>
        ),
        meta: { width: 150, sortField: 'status', sortValue: (row) => staffStatusRank(row.status) },
      },
      {
        id: 'home',
        header: t('supportSessions.staff.columns.home'),
        cell: ({ row }) =>
          row.original.inPlatformTenant ? (
            t('supportSessions.staff.home.platform')
          ) : (
            <Badge tone="warning">{t('supportSessions.staff.home.legacy', { name: row.original.homeDealershipName })}</Badge>
          ),
        // Wide enough for «Im Betrieb … – noch zu verschieben» with a Betrieb's name; a longer one ends in «…» (KAN-1207).
        meta: { width: 340, sortField: 'home', sortValue: staffHomeSortValue },
      },
      {
        id: 'mfa',
        header: t('supportSessions.staff.columns.mfa'),
        cell: ({ row }) => (
          <Badge tone={row.original.mfaEnrolled ? 'success' : 'destructive'} dot>
            {t(row.original.mfaEnrolled ? 'supportSessions.staff.mfa.yes' : 'supportSessions.staff.mfa.no')}
          </Badge>
        ),
        // The last two join as the width allows (ADR-377 (6)): the second factor first, then the running session.
        meta: { auto: 1, width: 150, sortField: 'mfa', sortValue: (row) => row.mfaEnrolled },
      },
      {
        id: 'session',
        header: t('supportSessions.staff.columns.session'),
        cell: ({ row }) =>
          row.original.runningSupportSessionId ? (
            <Badge tone="warning" dot>
              {t('supportSessions.staff.session.running')}
            </Badge>
          ) : (
            '—'
          ),
        meta: { auto: 2, width: 170, sortField: 'session', sortValue: (row) => row.runningSupportSessionId !== null },
      },
    ],
    [t],
  )
  const columnRegistry = useMemo(() => columnRegistryOf(columns), [columns])
  const columnLayout = useMemo(() => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry), [gridPrefs.columnLayout, columnRegistry])
  const allRows = useMemo(() => staff.data ?? [], [staff.data])

  // KAN-1207: every column filters, in the browser as the list sorts (ADR-338); the filters are in the URL.
  const filterFields = useMemo(() => buildStaffFilterFields(t), [t])
  const filtersParam = searchParams.get(STAFF_FILTERS_PARAM)
  // A predicate from the URL or a saved view that this grid does not apply is neither applied nor shown (ADR-102).
  const predicates = useMemo(() => offeredPredicates(parseFiltersParam(filtersParam), filterFields), [filtersParam, filterFields])
  const setPredicates = (next: FilterPredicate[]) => patchSearchParams({ [STAFF_FILTERS_PARAM]: next.length > 0 ? JSON.stringify(next) : null })
  /** A field's one filter (ADR-102) replaced, or dropped with `null`: the view is now the user's own. */
  const setFieldFilter = (fieldId: string, next: FilterPredicate | null) => {
    setPredicates([...predicates.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])
    setAppliedViewId(null)
  }
  const filtered = useMemo(() => filterStaff(allRows, predicates, filterFields, t, locale), [allRows, predicates, filterFields, t, locale])
  const rows = useMemo(() => sortRowsInBrowser(filtered, sort, columns, locale), [filtered, sort, columns, locale])

  // The toolbar line (ADR-377 (1)): one standard view, «Alle», with every holder; the user's own views follow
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
    { id: 'all', label: t('supportSessions.staff.views.all'), count: staff.data ? allRows.length : null },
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
      onRefresh={() => void staff.refetch()}
      refreshing={staff.isRefetching}
      labels={toolbarLabels}
    />
  )
  const picked = (staff.data ?? []).find((entry) => entry.id === staffUserId)

  const pick = (id: string | null) => {
    patchSearchParams({ staffUserId: id || null })
  }

  // ADR-061: the one definition of what can be done to a staff member from the list.
  const rowMenu = (row: PlatformStaffEntry): RowMenuGroups => {
    const why =
      row.id === user?.id
        ? t('supportSessions.staff.rowMenu.self')
        : row.status === 'deactivated'
          ? t('supportSessions.staff.rowMenu.deactivated')
          : undefined
    return {
      navigate: [{ label: t('supportSessions.staff.rowMenu.showSessions'), icon: <Headset size={16} />, onClick: () => pick(row.id) }],
      destructive: [
        {
          label: t('supportSessions.staff.rowMenu.revoke'),
          icon: <UserMinus size={16} />,
          onClick: () => {
            setReason('')
            setRefusal(null)
            revokeMissing.reset()
            setRevoking(row)
          },
          disabled: Boolean(why),
          disabledReason: why,
        },
      ],
    }
  }

  // KAN-847: the submits are never held back for an incomplete form; they say what is missing and send nothing.
  const grantMissing = useMissingFields({
    firstName: draft.firstName.trim() === '' ? t('supportSessions.staff.grantDialog.missing.firstName') : undefined,
    lastName: draft.lastName.trim() === '' ? t('supportSessions.staff.grantDialog.missing.lastName') : undefined,
    email: draft.email.trim() === '' ? t('supportSessions.staff.grantDialog.missing.email') : undefined,
  })
  const revokeMissing = useMissingFields({
    reason: reason.trim() === '' ? t('supportSessions.staff.revokeDialog.missing.reason') : undefined,
  })
  const refusalNotice = refusal && (
    <Alert color="red" role="alert">
      {refusal}
    </Alert>
  )

  return (
    <Stack gap="md">
      <Group justify="space-between" align="flex-start">
        <div>
          <PageTitle>{t('shell.nav.platformUsers')}</PageTitle>
          <Text size="sm" c="dimmed">
            {t('supportSessions.staff.intro')}
          </Text>
        </div>
        {!forbidden && (
          <Button
            leftSection={<UserPlus size={16} />}
            onClick={() => {
              setRefusal(null)
              grantMissing.reset()
              setGranting({})
            }}
          >
            {t('supportSessions.staff.grant')}
          </Button>
        )}
      </Group>
      {forbidden && (
        <Alert color="yellow" icon={<ShieldCheck size={16} />} title={t('supportSessions.staff.forbidden.title')}>
          {t('supportSessions.staff.forbidden.body')}
        </Alert>
      )}
      {staff.error && !forbidden && (
        <Alert color="red" role="alert">
          {t('supportSessions.staff.loadError')}
        </Alert>
      )}
      {notice && (
        <Alert color="green" role="status" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setNotice(null)}>
          {notice}
        </Alert>
      )}
      {error && (
        <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setError(null)}>
          {error}
        </Alert>
      )}
      {!forbidden && (
        <>
          {/* KAN-1583: no fixed box — the staff grid's card sizes to its rows, as the log's below. */}
          <DataGrid<PlatformStaffEntry>
            ariaLabel={t('supportSessions.staff.ariaLabel')}
            columns={columns}
            rows={rows}
            getRowId={(row) => row.id}
            sort={sort}
            onSortChange={setSort}
            density={density}
            loading={staff.isPending}
            fetchingNextPage={false}
            hasNextPage={false}
            onLoadMore={() => {}}
            total={rows.length}
            totalIsEstimate={false}
            isFiltered={predicates.length > 0}
            labels={{ ...labels, sortedBy }}
            toolbar={toolbar}
            headingFilters={{
              columnIds: new Set(filterFields.map((f) => f.id)),
              filteredIds: new Set(predicates.map((p) => p.fieldId)),
              renderEditor: (columnId, onClose) => renderEditor(columnId, { onClose }),
              labels: headingFilterLabels,
            }}
            emptyState={{
              icon: <ShieldUser size={24} />,
              title: t('supportSessions.staff.empty.title'),
              description: t('supportSessions.staff.empty.description'),
            }}
            emptyFilteredState={{
              icon: <ShieldUser size={24} />,
              title: t('supportSessions.staff.emptyFiltered.title'),
              description: t('supportSessions.staff.emptyFiltered.description'),
              action: (
                <Button variant="default" onClick={clearFilters}>
                  {t('supportSessions.staff.emptyFiltered.action')}
                </Button>
              ),
            }}
            rowActions={rowMenu}
            columnLayout={columnLayout}
            onColumnLayoutChange={gridPrefs.setColumnLayout}
          />
          <Group justify="space-between">
            <Title order={4}>
              {picked ? t('supportSessions.staff.sessionsOf', { name: fullName(picked) }) : t('supportSessions.log.platformTitle')}
            </Title>
            {picked && (
              <Button variant="subtle" onClick={() => pick(null)}>
                {t('supportSessions.staff.showAll')}
              </Button>
            )}
          </Group>
          {/* KAN-1583: the log takes the page's flow. A fixed box never held it: the kit's card sizes to its
              rows and scrolls inside its own 70vh scroller, so a box left space under a short log and was
              overrun by a long one. */}
          <SupportSessionLogGrid
            gridKey="platformSupportSessionLog"
            path={picked ? `/platform/support-sessions?staffUserId=${picked.id}` : '/platform/support-sessions'}
            showDealership
          />
        </>
      )}

      <FormDialog
        opened={granting !== null}
        onClose={() => setGranting(null)}
        title={t('supportSessions.staff.grantDialog.title')}
        onSubmit={() => {
          if (granting && grantMissing.guard()) grant.mutate(granting)
        }}
        submitLabel={t('supportSessions.staff.grantDialog.submit')}
        cancelLabel={t('common.cancel')}
        submitting={grant.isPending}
      >
        <Stack gap="sm">
          <Text fz="sm">{t('supportSessions.staff.grantDialog.body')}</Text>
          <TextInput
            label={t('supportSessions.staff.grantDialog.firstName')}
            value={draft.firstName}
            onChange={(e) => setDraft({ ...draft, firstName: e.currentTarget.value })}
            error={grantMissing.error('firstName')}
            required
          />
          <TextInput
            label={t('supportSessions.staff.grantDialog.lastName')}
            value={draft.lastName}
            onChange={(e) => setDraft({ ...draft, lastName: e.currentTarget.value })}
            error={grantMissing.error('lastName')}
            required
          />
          <TextInput
            label={t('supportSessions.staff.grantDialog.email')}
            type="email"
            value={draft.email}
            onChange={(e) => setDraft({ ...draft, email: e.currentTarget.value })}
            error={grantMissing.error('email')}
            required
          />
          {refusalNotice}
        </Stack>
      </FormDialog>

      <FormDialog
        opened={revoking !== null}
        onClose={() => setRevoking(null)}
        title={t('supportSessions.staff.revokeDialog.title')}
        onSubmit={() => {
          if (revoking && revokeMissing.guard()) revoke.mutate(revoking)
        }}
        submitLabel={t('supportSessions.staff.revokeDialog.submit')}
        cancelLabel={t('common.cancel')}
        submitting={revoke.isPending}
        destructive
      >
        {revoking && (
          <Stack gap="sm">
            <Text fz="sm">
              {revoking.inPlatformTenant
                ? t('supportSessions.staff.revokeDialog.bodyPlatform', { name: fullName(revoking) })
                : t('supportSessions.staff.revokeDialog.bodyLegacy', { name: fullName(revoking), home: revoking.homeDealershipName })}
            </Text>
            <Textarea
              label={t('supportSessions.staff.revokeDialog.reason')}
              placeholder={t('supportSessions.staff.revokeDialog.reasonPlaceholder')}
              value={reason}
              onChange={(e) => setReason(e.currentTarget.value)}
              error={revokeMissing.error('reason')}
              autosize
              minRows={2}
              required
            />
            {refusalNotice}
          </Stack>
        )}
      </FormDialog>
    </Stack>
  )
}
