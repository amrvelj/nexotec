import { useEffect, useMemo, useState } from 'react'
import { Alert, Button, Group, Stack, Tooltip } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useInfiniteQuery, useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { ShieldCheck, UserCog, UserPlus } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  Badge,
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
  type SavedView,
  type SortSpec,
  sortSpecFromQueryParam,
  sortSpecToQueryParam,
  toggleColumnVisibility,
  PrimaryActionButton,
} from '@nexotec/ui-kit'
import { api, ApiError } from '../../../api/client'
import type { GridSchemaRead, LocationList, OwnershipTransfersRead, UserAdminRead, UserDeactivatedRead, UserPage, UserStatus, UserUpdate } from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { UserDeactivateDialog } from '../components/users/UserDeactivateDialog'
import { closeOnly } from '../../../shared/closeOnly'
import { UserAvatar } from '../../../shared/UserAvatar'
import { UserFormDialog } from '../components/users/UserFormDialog'
import { buildUserRowMenu } from '../components/users/userRowMenu'
import { useFilterConditionLabels } from '../../../shared/grid/useFilterConditionLabels'
import { useGridToolbarLabels } from '../../../shared/grid/useGridToolbarLabels'
import { useFilterEditorLabels } from '../../../shared/grid/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../../../shared/grid/useGridFilterLabels'
import { useGridPreferences } from '../../../shared/grid/useGridPreferences'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { useSavedViews } from '../../../shared/grid/useSavedViews'
import { useUiPreferencesContext } from '../../../shared/UiPreferencesContext'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import {
  USER_STATUS_VALUES,
  accessRoleLabel,
  accessRoleSummary,
  applyUserFilters,
  buildUserFilterFields,
  displayUserStatus,
  employmentStatusLabel,
  ownedGroupLabel,
  refusalText,
  userDisplayName,
  userRoleLabel,
  userStatusLabel,
  userStatusTone,
} from '../userOptions'
import { useAdministeredDealership } from '../../../shared/useAdministeredDealership'
import { formatDateOnly, formatDateTime, todayLocalIsoDate } from '../../../shared/format'
import { useDataGridLabels } from '../../../shared/grid/useDataGridLabels'
import { defaultVisibilityOf } from '../../../shared/grid/gridDefaults'
import { sortableFieldsOf } from '../../../shared/grid/gridSchema'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { parseFiltersParam } from '../../../shared/grid/filtersParam'

const GRID_KEY = 'administration.users.list'

const DEFAULT_SORT: SortSpec[] = [
  { field: 'lastName', direction: 'asc' },
  { field: 'firstName', direction: 'asc' },
]

type Chip = 'all' | UserStatus
/** The tabs of the toolbar line (KAN-1207): «Alle», then each status, as the chips were. */
const VIEWS: Chip[] = ['all', ...USER_STATUS_VALUES]
const isChip = (value: string | undefined): value is Chip => value !== undefined && (VIEWS as string[]).includes(value)

/**
 * KAN-200 — Dealer Administration › Users (FR-A-09…13, D-A-35): the one
 * screen a manager uses every week. The list is the ordinary overview
 * grid (ADR-056: search and the status tab live in the URL; ADR-060: every
 * stored field is a column, a documented subset visible); invite and edit
 * share one dialog; deactivation carries the reassignment step. Manager-
 * only at the API (`dealership_users`): a 403 is said on screen (A-RULE-7);
 * the «Verwaltung» group and its screens are the Betriebs-Admin's and platform staff's (KAN-910, D-A-45), anyone else gets the refusal page. There is no delete (A-RULE-5).
 *
 * KAN-461 PR-4b: on the list-query layer (ADR-179) — which headers sort, the filter
 * fields and the default columns are the served schema's (`…/users/grid-schema`); a
 * column keeps its id (saved layouts name it) and says its schema field as `sortField`.
 * Each filter is sent as `filter=field:op[:value]`, beside the status tab and the search.
 * Every column sorts and filters (U-10), those worked out from other records too (access,
 * sites, colleagues' names, the other Betriebe - the last over what the reader may see).
 */
export function UsersListPage() {
  const { t, i18n } = useTranslation()
  const dataGridLabels = useDataGridLabels()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const { user: me } = useAuth()
  const { dealershipId } = useAdministeredDealership()
  const { density, setDensity } = useUiPreferencesContext()
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: DEFAULT_SORT })
  const savedViews = useSavedViews(GRID_KEY)
  const conditionLabels = useFilterConditionLabels()
  const toolbarLabels = useGridToolbarLabels()
  const editorLabels = useFilterEditorLabels()
  const filterPanelLabels = useGridFilterPanelLabels()
  const headingFilterLabels = useHeadingFilterLabels()
  const sortedBy = useGridSortedByLabel()
  const queryClient = useQueryClient()
  const [searchParams, patchSearchParams] = useSearchParamsPatch()
  const statusParam = searchParams.get('status') ?? undefined
  const chip: Chip = isChip(statusParam) ? statusParam : 'all'

  // The served registry: which headers sort, which fields filter, which columns show by default.
  // Fetched once; the list waits for it, so a link's sort is neither dropped nor sent unchecked meanwhile.
  const { data: gridSchema, error: schemaError, refetch: refetchSchema } = useQuery({
    queryKey: ['grid-schema', 'users', dealershipId],
    queryFn: () => api.get<GridSchemaRead>(`/dealerships/${dealershipId}/users/grid-schema`),
    staleTime: Infinity,
    enabled: dealershipId !== '',
  })
  const sortableFields = useMemo(() => sortableFieldsOf(gridSchema), [gridSchema])
  // ADR-056: the sort is part of the shareable URL; the grid preference is
  // the fallback when the URL carries none. Only the fields the API sorts by are kept.
  const sort = (searchParams.get('sort') ? sortSpecFromQueryParam(searchParams.get('sort')) : gridPrefs.sort).filter((s) =>
    sortableFields.has(s.field),
  )
  const sortParam = sortSpecToQueryParam(sort)
  const urlPredicates = parseFiltersParam(searchParams.get('filters'))

  const updateUrl = patchSearchParams

  const setSort = (next: SortSpec[]) => {
    gridPrefs.setSort(next)
    updateUrl({ sort: sortSpecToQueryParam(next) ?? null })
  }
  const setPredicates = (next: FilterPredicate[]) => {
    updateUrl({ filters: next.length > 0 ? JSON.stringify(next) : null })
  }
  // The filter fields are the served schema's; empty until it has arrived (the list waits for it).
  const filterFields = useMemo(() => buildUserFilterFields(t, gridSchema), [t, gridSchema])
  // KAN-458: a predicate from the URL or a saved view this grid does not offer is neither sent nor shown.
  const predicates = offeredPredicates(urlPredicates, filterFields)

  const [query, setQuery] = useState(() => searchParams.get('q') ?? '')
  const [debouncedQuery] = useDebouncedValue(query, 250)
  useEffect(() => {
    updateUrl({ q: debouncedQuery || null })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debouncedQuery])

  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [actionNotice, setActionNotice] = useState<string | null>(null)
  const [form, setForm] = useState<{ user: UserAdminRead | null } | null>(null) // without a user: an invitation
  // The reassignment dialog: deactivating a user, or handing over what a
  // (deactivated) user still owns — the retry after a module failed.
  const [reassigning, setReassigning] = useState<{ user: UserAdminRead; mode: 'deactivate' | 'transfer' } | null>(null)
  const resendKey = useIdempotencyKey()

  const usersKey = ['users', dealershipId] as const
  const { data, fetchNextPage, hasNextPage, isFetchingNextPage, isLoading, isError, error, refetch, isRefetching } =
    useInfiniteQuery({
      queryKey: [...usersKey, 'list', debouncedQuery, chip, sortParam, predicates],
      queryFn: async ({ pageParam }: { pageParam: string | null }) => {
        const params = new URLSearchParams()
        if (debouncedQuery) params.set('q', debouncedQuery)
        if (chip !== 'all') params.set('status', chip)
        if (sortParam) params.set('sort', sortParam)
        applyUserFilters(params, predicates, filterFields)
        params.set('limit', '50')
        if (pageParam) params.set('cursor', pageParam)
        return api.get<UserPage>(`/dealerships/${dealershipId}/users?${params.toString()}`)
      },
      initialPageParam: null as string | null,
      getNextPageParam: (lastPage) => lastPage.nextCursor,
      enabled: dealershipId !== '' && gridSchema !== undefined,
    })
  // The schema is behind the same permission as the list: either refusal is the screen's.
  const forbidden = (error instanceof ApiError && error.status === 403) || (schemaError instanceof ApiError && schemaError.status === 403)
  const schemaFailed = schemaError !== null && !forbidden

  // The pickers' data: the Betrieb's sites and its people (line manager,
  // the receivers of a leaver's records). Loaded once the list is allowed.
  const locations = useQuery({
    queryKey: [...usersKey, 'locations'],
    queryFn: () => api.get<LocationList>(`/dealerships/${dealershipId}/locations`),
    enabled: dealershipId !== '' && !forbidden,
  })
  const colleagues = useQuery({
    queryKey: [...usersKey, 'colleagues'],
    // Every person of the Betrieb, page by page: the line-manager picker and
    // the receivers of a leaver's records must not stop at the first page.
    queryFn: async () => {
      const items: UserAdminRead[] = []
      let cursor: string | null = null
      do {
        const page: UserPage = await api.get<UserPage>(
          `/dealerships/${dealershipId}/users?limit=100${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`,
        )
        items.push(...page.items)
        cursor = page.nextCursor ?? null
      } while (cursor)
      return { items }
    },
    enabled: dealershipId !== '' && !forbidden,
  })

  // Each tab's count, a one-row read of its status alone — never the current search or filters.
  const viewCounts = useQueries({
    queries: VIEWS.map((v) => ({
      queryKey: [...usersKey, 'view-count', v],
      queryFn: () =>
        api.get<UserPage>(`/dealerships/${dealershipId}/users?${new URLSearchParams(v === 'all' ? { limit: '1' } : { status: v, limit: '1' })}`),
      enabled: dealershipId !== '' && !forbidden,
    })),
    // Only the counts reach the page, so a write marking every answer stale re-renders nothing (KAN-1158).
    combine: (results) => results.map((result) => (result.data ? { total: result.data.total, totalIsEstimate: result.data.totalIsEstimate } : null)),
  })

  const rows = useMemo(() => data?.pages.flatMap((page) => page.items) ?? [], [data])
  const total = data?.pages[0]?.total ?? null
  const totalIsEstimate = data?.pages[0]?.totalIsEstimate ?? false
  const locationName = useMemo(() => {
    const byId = new Map((locations.data?.items ?? []).map((l) => [l.id, l.name]))
    return (id: string | null | undefined) => (id ? (byId.get(id) ?? '—') : '—')
  }, [locations.data])
  const colleagueName = useMemo(() => {
    const byId = new Map((colleagues.data?.items ?? []).map((c) => [c.id, userDisplayName(c)]))
    return (id: string | null | undefined) => (id ? (byId.get(id) ?? '—') : '—')
  }, [colleagues.data])

  const invalidate = () => queryClient.invalidateQueries({ queryKey: usersKey })
  // Refresh reads the rows and the tabs' counts again (the counts sit under the same key).
  const refreshAll = () => void invalidate()

  const say = (err: unknown, fallbackKey: string) => {
    // A refusal with a reason code (the last-manager rule) in the UI language;
    // one without says the action failed in the action's own words (KAN-437).
    setActionError(refusalText(t, err, fallbackKey))
    if (err instanceof ApiError && err.status === 409) void invalidate()
  }

  const resendInvitation = async (user: UserAdminRead) => {
    setActionError(null)
    try {
      const path = `/dealerships/${dealershipId}/users/${user.id}/invitations`
      await api.post(path, undefined, resendKey.headers([path]))
      resendKey.renew()
      await invalidate()
    } catch (err) {
      say(err, 'usersAdmin.actions.resendFailed')
    }
  }

  const setStatus = async (user: UserAdminRead, status: 'active' | 'suspended') => {
    setActionError(null)
    try {
      // A reactivation after a termination brings the employment back too, and
      // one after an expired window clears it — the nightly job would otherwise
      // deactivate the person again that night (KAN-200 lifecycle).
      const expired = user.validTo !== null && user.validTo !== undefined && user.validTo < todayLocalIsoDate()
      const body: UserUpdate =
        status === 'active'
          ? {
              status,
              ...(user.employmentStatus === 'terminated' ? { employmentStatus: 'active' as const } : {}),
              ...(expired ? { validTo: null } : {}),
            }
          : { status }
      await api.patch<UserAdminRead>(`/dealerships/${dealershipId}/users/${user.id}`, body, { 'If-Match': String(user.version) })
      // FR-A-12: an end date is never dropped silently — the manager is told,
      // and sets the new one in the edit dialog.
      if (status === 'active' && expired) setActionNotice(t('usersAdmin.actions.validToCleared', { name: userDisplayName(user), date: formatDateOnly(user.validTo!, locale) }))
      await invalidate()
    } catch (err) {
      say(err, 'usersAdmin.actions.statusFailed')
    }
  }

  const columns: GridColumnDef<UserAdminRead>[] = useMemo(() => {
    const text = (
      id: string,
      header: string,
      pick: (row: UserAdminRead) => string | null | undefined,
      defaultVisible = false,
      sortField?: string,
    ): GridColumnDef<UserAdminRead> => ({
      id,
      header,
      cell: ({ row }) => pick(row.original) || '—',
      meta: { defaultVisible, sortField, exportValue: (row) => pick(row) ?? '' },
    })
    return [
      {
        id: 'name',
        header: t('usersAdmin.columns.name'),
        // KAN-401: the person's photo (or initials) beside the name.
        cell: ({ row }) => (
          <Group gap="xs" wrap="nowrap">
            <UserAvatar
              photoPath={`/dealerships/${dealershipId}/users/${row.original.id}/photo`}
              hasPhoto={row.original.hasPhoto ?? false}
              version={row.original.version}
              name={userDisplayName(row.original)}
              size="xs"
            />
            <span>{userDisplayName(row.original)}</span>
          </Group>
        ),
        // Wide enough for a name beside its address at default density: the
        // pinned column's own minimum (120 px) squeezed the name out; the
        // photo beside it (KAN-401) takes another 30 px.
        meta: { pinned: 'left', locked: true, width: 330, sortField: 'lastName', secondary: (row) => row.email },
      },
      {
        id: 'status',
        header: t('usersAdmin.columns.status'),
        cell: ({ row }) => {
          const status = displayUserStatus(row.original.status, row.original.invitationExpiresAt)
          return (
            <Badge tone={userStatusTone(status)} dot>
              {userStatusLabel(t, status)}
            </Badge>
          )
        },
        meta: { sortField: 'status', exportValue: (row) => userStatusLabel(t, displayUserStatus(row.status, row.invitationExpiresAt)) },
      },
      text('jobTitle', t('usersAdmin.columns.jobTitle'), (row) => userRoleLabel(t, row.role), true, 'role'),
      {
        id: 'access',
        header: t('usersAdmin.columns.access'),
        cell: ({ row }) => {
          const roles = row.original.accessRoles.filter((r) => r !== 'platform_admin')
          const [primary, ...rest] = roles
          if (!primary) return '—'
          const shown = rest.length > 0 ? `${accessRoleLabel(t, primary)} +${rest.length}` : accessRoleLabel(t, primary)
          // KAN-1640: what each of the user's roles may change, beside the cell.
          return (
            <Tooltip
              multiline
              w={320}
              withinPortal
              label={
                <Stack gap={4}>
                  {roles.map((r) => (
                    <span key={r}>
                      {accessRoleLabel(t, r)}: {accessRoleSummary(t, r)}
                    </span>
                  ))}
                </Stack>
              }
            >
              <span data-testid="access-roles">{shown}</span>
            </Tooltip>
          )
        },
        // Sorted by the codes the cell shows (`platform_admin` left out), filtered by role.
        meta: { sortField: 'accessRoles', exportValue: (row) => row.accessRoles.map((r) => accessRoleLabel(t, r)).join(', ') },
      },
      {
        id: 'manager',
        header: t('usersAdmin.columns.manager'),
        cell: ({ row }) => (row.original.isDealerManager ? <Badge tone="purple">{t('usersAdmin.managerBadge')}</Badge> : '—'),
        meta: { sortField: 'isDealerManager', exportValue: (row) => (row.isDealerManager ? t('common.yes') : t('common.no')) },
      },
      // KAN-407 (ADR-060): the sister Betriebe the user also works in, as far
      // as the reader may see them (KAN-199) - the server sorts and filters
      // over the same ones.
      text('otherDealerships', t('usersAdmin.columns.otherDealerships'), (row) => row.otherDealershipNames?.join(', '), true, 'otherDealerships'),
      text(
        'primaryLocation',
        t('usersAdmin.columns.primaryLocation'),
        (row) => (row.primaryLocationId ? locationName(row.primaryLocationId) : null),
        true,
        'primaryLocation',
      ),
      {
        id: 'lastLogin',
        header: t('usersAdmin.columns.lastLogin'),
        cell: ({ row }) => (row.original.lastLoginAt ? formatDateTime(row.original.lastLoginAt, locale) : '—'),
        meta: { align: 'right', sortField: 'lastLoginAt', exportValue: (row) => (row.lastLoginAt ? formatDateTime(row.lastLoginAt, locale) : '') },
      },
      {
        id: 'validTo',
        header: t('usersAdmin.columns.validTo'),
        cell: ({ row }) => (row.original.validTo ? formatDateOnly(row.original.validTo, locale) : '—'),
        meta: { align: 'right', defaultVisible: false, sortField: 'validTo', exportValue: (row) => (row.validTo ? formatDateOnly(row.validTo, locale) : '') },
      },
      {
        id: 'validFrom',
        header: t('usersAdmin.columns.validFrom'),
        cell: ({ row }) => (row.original.validFrom ? formatDateOnly(row.original.validFrom, locale) : '—'),
        meta: { align: 'right', defaultVisible: false, sortField: 'validFrom', exportValue: (row) => (row.validFrom ? formatDateOnly(row.validFrom, locale) : '') },
      },
      text('email', t('usersAdmin.columns.email'), (row) => row.email, false, 'email'),
      text('mobile', t('usersAdmin.columns.mobile'), (row) => row.phone, false, 'phone'),
      text('directDial', t('usersAdmin.columns.directDial'), (row) => row.directDial, false, 'directDial'),
      text('department', t('usersAdmin.columns.department'), (row) => row.department, false, 'department'),
      text('employeeNumber', t('usersAdmin.columns.employeeNumber'), (row) => row.employeeNumber, false, 'employeeNumber'),
      text(
        'lineManager',
        t('usersAdmin.columns.lineManager'),
        (row) => (row.lineManagerUserId ? colleagueName(row.lineManagerUserId) : null),
        false,
        'lineManager',
      ),
      text(
        'additionalLocations',
        t('usersAdmin.columns.additionalLocations'),
        (row) => (row.additionalLocationIds ?? []).map(locationName).join(', '),
        false,
        'additionalLocations',
      ),
      text('employmentStatus', t('usersAdmin.columns.employmentStatus'), (row) => employmentStatusLabel(t, row.employmentStatus), false, 'employmentStatus'),
      text('salesAdvisorCode', t('usersAdmin.columns.salesAdvisorCode'), (row) => row.salesAdvisorCode, false, 'salesAdvisorCode'),
      text('commissionRelevant', t('usersAdmin.columns.commissionRelevant'), (row) => (row.commissionRelevant ? t('common.yes') : t('common.no')), false, 'commissionRelevant'),
      {
        id: 'invitedAt',
        header: t('usersAdmin.columns.invitedAt'),
        cell: ({ row }) => (row.original.invitedAt ? formatDateTime(row.original.invitedAt, locale) : '—'),
        meta: { align: 'right', defaultVisible: false, sortField: 'invitedAt', exportValue: (row) => (row.invitedAt ? formatDateTime(row.invitedAt, locale) : '') },
      },
      {
        id: 'deactivatedAt',
        header: t('usersAdmin.columns.deactivatedAt'),
        cell: ({ row }) => (row.original.deactivatedAt ? formatDateTime(row.original.deactivatedAt, locale) : '—'),
        meta: { align: 'right', defaultVisible: false, sortField: 'deactivatedAt', exportValue: (row) => (row.deactivatedAt ? formatDateTime(row.deactivatedAt, locale) : '') },
      },
      text('deactivationReason', t('usersAdmin.columns.deactivationReason'), (row) => row.deactivationReason, false, 'deactivationReason'),
      text('signature', t('usersAdmin.columns.signature'), (row) => (row.hasSignatureImage ? t('common.yes') : t('common.no')), false, 'hasSignatureImage'),
      // KAN-413 (ADR-060) — the user's own settings (My account, KAN-201),
      // read-only here. No language set = the Betrieb's default.
      text(
        'correspondenceLanguage',
        t('usersAdmin.columns.correspondenceLanguage'),
        (row) => (row.correspondenceLanguage ? t(`account.languages.${row.correspondenceLanguage}`) : t('usersAdmin.correspondenceLanguageDefault')),
        false,
        'correspondenceLanguage',
      ),
      text('signatureBlock', t('usersAdmin.columns.signatureBlock'), (row) => row.signatureBlock?.replace(/\s*\n\s*/g, ' · '), false, 'signatureBlock'),
      // ADR-060: who created and last changed the row are stored too (by id;
      // shown, sorted and filtered by the name).
      text('createdBy', t('usersAdmin.columns.createdBy'), (row) => (row.createdBy ? colleagueName(row.createdBy) : null), false, 'createdBy'),
      text('updatedBy', t('usersAdmin.columns.updatedBy'), (row) => (row.updatedBy ? colleagueName(row.updatedBy) : null), false, 'updatedBy'),
      {
        id: 'createdAt',
        header: t('usersAdmin.columns.createdAt'),
        cell: ({ row }) => formatDateTime(row.original.createdAt, locale),
        meta: { align: 'right', defaultVisible: false, sortField: 'createdAt', exportValue: (row) => formatDateTime(row.createdAt, locale) },
      },
      {
        id: 'updatedAt',
        header: t('usersAdmin.columns.updatedAt'),
        cell: ({ row }) => formatDateTime(row.original.updatedAt, locale),
        meta: { align: 'right', defaultVisible: false, sortField: 'updatedAt', exportValue: (row) => formatDateTime(row.updatedAt, locale) },
      },
    ]
  }, [t, locale, locationName, colleagueName, dealershipId])

  // A header sorts when the served registry sorts its field, and every column names one (U-10);
  // its default visibility is the registry's, from the bundled copy until the served one answers (KAN-946).
  const servedColumns: GridColumnDef<UserAdminRead>[] = useMemo(() => {
    const defaults = defaultVisibilityOf(gridSchema, '/v1/dealerships/{dealership_id}/users')
    return columns.map((c) => {
      const field = c.meta?.sortField
      if (!field) return c
      return {
        ...c,
        meta: {
          ...c.meta,
          sortField: sortableFields.has(field) ? field : undefined,
          defaultVisible: c.meta?.locked || (defaults.get(field) ?? false),
        },
      }
    })
  }, [columns, gridSchema, sortableFields])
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
  const columnLayout = useMemo(() => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry), [gridPrefs.columnLayout, columnRegistry])

  const isFiltered = debouncedQuery.length > 0 || chip !== 'all' || predicates.length > 0

  /** A field's one filter (ADR-102) replaced, or dropped with `null`: the view is now the user's own. */
  const setFieldFilter = (fieldId: string, next: FilterPredicate | null) => {
    setPredicates([...predicates.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])
    setAppliedViewId(null)
  }
  // An own view opens the tab it was saved on (`scope`, ADR-416), else «Alle»; sort and filters in one write.
  const applyOwnView = (own: SavedView) => {
    setAppliedViewId(own.id)
    if (own.snapshot.sort) gridPrefs.setSort(own.snapshot.sort)
    if (own.snapshot.columnLayout) gridPrefs.setColumnLayout(own.snapshot.columnLayout)
    const target = isChip(own.snapshot.scope) ? own.snapshot.scope : 'all'
    updateUrl({
      status: target === 'all' ? null : target,
      sort: own.snapshot.sort ? (sortSpecToQueryParam(own.snapshot.sort) ?? null) : null,
      filters: own.snapshot.filters && own.snapshot.filters.length > 0 ? JSON.stringify(own.snapshot.filters) : null,
    })
  }
  // ADR-102: an own view the grid narrowed — a filter it does not offer, or a tab it no longer has — is no tab's.
  const appliedView = savedViews.views.find((v) => v.id === appliedViewId)
  const ownViewId =
    appliedView &&
    (appliedView.snapshot.scope === undefined || isChip(appliedView.snapshot.scope)) &&
    offeredPredicates(appliedView.snapshot.filters ?? [], filterFields).length === (appliedView.snapshot.filters ?? []).length
      ? appliedView.id
      : null
  const toolbarViews: GridToolbarView[] = [
    ...VIEWS.map((v, i) => ({
      id: v,
      label: v === 'all' ? t('usersAdmin.views.all') : userStatusLabel(t, v),
      count: viewCounts[i]?.total ?? null,
      countIsEstimate: viewCounts[i]?.totalIsEstimate ?? false,
    })),
    ...savedViews.views.map((own) => ({ id: own.id, label: own.name, own: true, isDefault: own.isDefault })),
  ]
  const selectView = (id: string) => {
    if (isChip(id)) {
      setAppliedViewId(null)
      updateUrl({ status: id === 'all' ? null : id })
      return
    }
    const own = savedViews.views.find((v) => v.id === id)
    if (own) applyOwnView(own)
  }

  /** The one filter editor (ADR-377 (2)) for a field, as a heading's sign and «Filter» open it. */
  const renderEditor = (fieldId: string, nav: { onClose: () => void; onBack?: () => void }) => {
    const field = filterFields.find((f) => f.id === fieldId)
    if (!field) return null
    // The users' column ids predate the schema: a column names its field in `meta.sortField`.
    const column = columns.find((c) => (c.meta?.sortField ?? c.id) === fieldId)
    const columnId = column ? String(column.id) : undefined
    const shown = columnId !== undefined && !columnLayout.hidden.includes(columnId)
    const entry = columnRegistry.find((e) => e.id === columnId)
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
          shown && entry && !entry.locked && columnId
            ? () => {
                gridPrefs.setColumnLayout(toggleColumnVisibility(columnLayout, columnId, false, Boolean(entry.auto)))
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
  // A heading's sign opens its field's editor: the column → field map, since the ids differ (above). Read from
  // the column definitions, not `servedColumns`, which drops `sortField` where the schema does not sort a field.
  const fieldOfColumn = new Map(columns.filter((c) => c.meta?.sortField).map((c) => [String(c.id), c.meta!.sortField!]))
  const filterFieldIds = new Set(filterFields.map((f) => f.id))
  const filterableColumnIds = new Set([...fieldOfColumn].filter(([, field]) => filterFieldIds.has(field)).map(([column]) => column))
  const filteredColumnIds = new Set([...fieldOfColumn].filter(([, field]) => predicates.some((p) => p.fieldId === field)).map(([column]) => column))

  const toolbar = (
    <GridToolbar
      views={toolbarViews}
      activeViewId={appliedViewId ? ownViewId : chip}
      onSelectView={selectView}
      ownViews={{
        // The tab it is saved on is part of the view: opened again, it shows these rows (KAN-1181).
        onSave: (name) =>
          setAppliedViewId(
            savedViews.saveView(name, {
              sort,
              columnLayout: gridPrefs.columnLayout ?? undefined,
              filters: predicates,
              ...(chip === 'all' ? {} : { scope: chip }),
            }),
          ),
        onSetDefault: savedViews.setDefaultView,
        onDelete: (id) => {
          savedViews.deleteView(id)
          if (appliedViewId === id) setAppliedViewId(null)
        },
      }}
      search={{ value: query, onChange: setQuery, placeholder: t('usersAdmin.searchPlaceholder') }}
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
      onRefresh={refreshAll}
      refreshing={isRefetching}
      labels={toolbarLabels}
    />
  )

  const onSaved = async () => {
    setForm(closeOnly(form))
    await invalidate()
  }
  const onReassigned = async (result: UserDeactivatedRead | OwnershipTransfersRead, mode: 'deactivate' | 'transfer') => {
    setReassigning(closeOnly(reassigning))
    // A module that failed leaves its records with the person: said here, with
    // the retry at hand (the row menu's hand-over). The reason is a stable
    // code (`module_failed`, or the module's own refusal), never an exception.
    if (result.failed && result.failed.length > 0) {
      const groups = result.failed
        .map((f) => `${ownedGroupLabel(t, f.module, f.group)} (${t([`usersAdmin.failureReason.${f.reason}`, 'usersAdmin.failureReason.module_failed'])})`)
        .join('; ')
      setActionError(t(mode === 'deactivate' ? 'usersAdmin.actions.handOverFailedAfterDeactivation' : 'usersAdmin.actions.handOverFailed', { groups }))
    }
    await invalidate()
  }

  return (
    <Stack gap="md">
      <Group justify="flex-end">
        <PrimaryActionButton leftSection={<UserPlus size={16} />} onClick={() => setForm({ user: null })} disabled={forbidden}>
          {t('usersAdmin.invite')}
        </PrimaryActionButton>
      </Group>

      {forbidden && (
        <Alert color="yellow" icon={<ShieldCheck size={16} />} title={t('usersAdmin.forbidden.title')}>
          {t('usersAdmin.forbidden.body')}
        </Alert>
      )}
      {actionError && (
        <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setActionError(null)}>
          {actionError}
        </Alert>
      )}
      {actionNotice && (
        <Alert color="yellow" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setActionNotice(null)}>
          {actionNotice}
        </Alert>
      )}

      <DataGrid<UserAdminRead>
        columns={servedColumns}
        rows={rows}
        getRowId={(row) => row.id}
        sort={sort}
        onSortChange={setSort}
        density={density}
        // ADR-061: the row menu is the one definition — a deactivated user is
        // not edited (the API refuses; the menu says why), so a click does nothing.
        onRowActivate={(row) => {
          if (row.status !== 'deactivated') setForm({ user: row })
        }}
        // A failed schema read is said, never an endless skeleton (as the valuations, KAN-461 PR-4a).
        loading={!schemaFailed && !forbidden && (isLoading || gridSchema === undefined)}
        refetching={isRefetching && !isLoading}
        fetchingNextPage={isFetchingNextPage}
        hasNextPage={Boolean(hasNextPage)}
        onLoadMore={() => fetchNextPage()}
        error={(isError || schemaFailed) && !forbidden ? t('usersAdmin.loadError') : null}
        onRetry={() => (schemaFailed ? void refetchSchema() : void refetch())}
        total={total}
        totalIsEstimate={totalIsEstimate}
        isFiltered={isFiltered}
        columnLayout={columnLayout}
        onColumnLayoutChange={gridPrefs.setColumnLayout}
        rowActions={(row) =>
          buildUserRowMenu(
            t,
            row,
            {
              onEdit: () => setForm({ user: row }),
              onResendInvitation: () => void resendInvitation(row),
              onSuspend: () => void setStatus(row, 'suspended'),
              onReactivate: () => void setStatus(row, 'active'),
              onHandOver: () => setReassigning({ user: row, mode: 'transfer' }),
              onDeactivate: () => setReassigning({ user: row, mode: 'deactivate' }),
            },
            { isSelf: row.id === me?.id },
          )
        }
        labels={{ ...dataGridLabels, sortedBy }}
        toolbar={toolbar}
        headingFilters={{
          columnIds: filterableColumnIds,
          filteredIds: filteredColumnIds,
          renderEditor: (columnId, onClose) => renderEditor(fieldOfColumn.get(columnId) ?? columnId, { onClose }),
          labels: headingFilterLabels,
        }}
        emptyState={{
          icon: <UserCog size={24} />,
          title: t('usersAdmin.emptyState.title'),
          description: t('usersAdmin.emptyState.description'),
          action: (
            <Button onClick={() => setForm({ user: null })} disabled={forbidden}>
              {t('usersAdmin.invite')}
            </Button>
          ),
        }}
        emptyFilteredState={{
          icon: <UserCog size={24} />,
          title: t('usersAdmin.emptyFilteredState.title'),
          description: t('usersAdmin.emptyFilteredState.description'),
          action: (
            <Button
              variant="default"
              onClick={() => {
                setQuery('')
                // Every row again: no own view is current any more (as the valuations list).
                setAppliedViewId(null)
                updateUrl({ q: null, status: null, filters: null })
              }}
            >
              {t('usersAdmin.emptyFilteredState.action')}
            </Button>
          ),
        }}
      />

      <UserFormDialog
        opened={form !== null}
        onClose={() => setForm(closeOnly(form))}
        dealershipId={dealershipId}
        user={form?.user ?? null}
        locations={locations.data?.items ?? []}
        colleagues={colleagues.data?.items ?? []}
        selfId={me?.id ?? ''}
        onSaved={() => void onSaved()}
        onMembershipsChanged={() => void invalidate()}
      />
      <UserDeactivateDialog
        opened={reassigning !== null}
        onClose={() => setReassigning(closeOnly(reassigning))}
        dealershipId={dealershipId}
        user={reassigning?.user ?? null}
        mode={reassigning?.mode ?? 'deactivate'}
        colleagues={colleagues.data?.items ?? []}
        onDone={(result) => void onReassigned(result, reassigning?.mode ?? 'deactivate')}
      />
    </Stack>
  )
}
