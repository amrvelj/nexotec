import { useMemo, useState, type ReactNode } from 'react'
import { Alert, Stack } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { CalendarClock, Pencil, Trash2 } from 'lucide-react'
import { Badge, DataGrid, defaultColumnLayout, GridToolbar, PrimaryActionButton, sortRowsInBrowser, type GridColumnDef } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { WorktimeTemplateRead } from '../../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { closeOnly } from '../../../../shared/closeOnly'
import { formatHoursMinutes } from '../../../../shared/format'
import { columnRegistryOf } from '../../../../shared/grid/columnRegistry'
import { useDataGridLabels } from '../../../../shared/grid/useDataGridLabels'
import { useGridPreferences } from '../../../../shared/grid/useGridPreferences'
import { useGridToolbarLabels } from '../../../../shared/grid/useGridToolbarLabels'
import { useSortInUrl } from '../../../../shared/grid/useSortInUrl'
import { useUiPreferencesContext } from '../../../../shared/UiPreferencesContext'
import { ConfirmDialog } from '../plannerResources/PlannerDialogs'
import { SectionHead } from './SectionHead'
import { TemplateDialog } from './TemplateDialog'
import { weekdaysText } from './weekForm'
import { templatesQuery, workingTimeKey, worktimePath } from './workingTimeQueries'

const GRID_KEY = 'administration.working-time.templates'

/**
 * «Arbeitszeitmodelle» (FR-Z-13): the Betrieb's templates. A handful, so the plain grid: read whole,
 * the full week first as the API orders them, sorted in the browser, no filters. A template is copied
 * into a person's pattern, so changing or deleting one changes nobody's hours — the page says so.
 */
export function TemplatesSection({ dealershipId, canWrite, switcher }: { dealershipId: string; canWrite: boolean; switcher: ReactNode }) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const queryClient = useQueryClient()
  const labels = useDataGridLabels()
  const toolbarLabels = useGridToolbarLabels()
  const { density, setDensity } = useUiPreferencesContext()
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: [] })
  const [sort, setSort] = useSortInUrl(gridPrefs)
  const templates = useQuery(templatesQuery(dealershipId))
  const [dialog, setDialog] = useState<{ entry: WorktimeTemplateRead | null } | null>(null)
  const [deleting, setDeleting] = useState<WorktimeTemplateRead | null>(null)

  const path = `${worktimePath(dealershipId)}/templates`
  const refresh = () => queryClient.invalidateQueries({ queryKey: workingTimeKey(dealershipId) })
  const reload = () => {
    setDialog(null)
    setDeleting(null)
    void refresh()
  }

  const columns: GridColumnDef<WorktimeTemplateRead>[] = useMemo(() => {
    const yesNo = (value: boolean) => t(value ? 'common.yes' : 'common.no')
    const daysOf = (row: WorktimeTemplateRead, week: number) =>
      weekdaysText(
        row.days.filter((day) => (day.week ?? 1) === week).map((day) => day.weekday),
        (weekday) => t(`workingTime.weekdaysShort.${weekday}`),
      ) || t('workingTime.week.off')
    const days = (row: WorktimeTemplateRead) => (row.twoWeeks ? `${daysOf(row, 1)} / ${daysOf(row, 2)}` : daysOf(row, 1))
    const rhythm = (row: WorktimeTemplateRead) => t(row.twoWeeks ? 'workingTime.templates.twoWeeks' : 'workingTime.templates.oneWeek')
    return [
      {
        id: 'name',
        header: t('workingTime.templates.columns.name'),
        cell: ({ row }) => row.original.name,
        meta: { locked: true, grow: true, width: 260, sortField: 'name', sortValue: (r) => r.name },
      },
      {
        id: 'isFullTime',
        header: t('workingTime.templates.columns.fullTime'),
        cell: ({ row }) => (row.original.isFullTime ? <Badge tone="purple">{t('workingTime.templates.fullTimeBadge')}</Badge> : '—'),
        meta: { sortField: 'isFullTime', sortValue: (r) => yesNo(r.isFullTime) },
      },
      { id: 'days', header: t('workingTime.templates.columns.days'), cell: ({ row }) => days(row.original), meta: { sortField: 'days', sortValue: days } },
      { id: 'twoWeeks', header: t('workingTime.templates.columns.rhythm'), cell: ({ row }) => rhythm(row.original), meta: { sortField: 'twoWeeks', sortValue: rhythm } },
      {
        id: 'weekMinutes',
        header: t('workingTime.templates.columns.weekMinutes'),
        cell: ({ row }) => formatHoursMinutes(row.original.weekMinutes),
        meta: { align: 'right', mono: true, sortField: 'weekMinutes', sortValue: (r) => r.weekMinutes },
      },
      { id: 'stamps', header: t('workingTime.templates.columns.stamps'), cell: ({ row }) => yesNo(row.original.stamps), meta: { sortField: 'stamps', sortValue: (r) => yesNo(r.stamps) } },
    ]
  }, [t])
  const columnRegistry = useMemo(() => columnRegistryOf(columns), [columns])
  const columnLayout = useMemo(() => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry), [gridPrefs.columnLayout, columnRegistry])
  const items = useMemo(() => templates.data?.items ?? [], [templates.data])
  const rows = useMemo(() => sortRowsInBrowser(items, sort, columns, locale), [items, sort, columns, locale])

  return (
    <Stack gap="md" component="section" aria-label={t('workingTime.templates.title')}>
      <SectionHead
        switcher={switcher}
        text={t('workingTime.templates.intro')}
        action={
          canWrite && (
            <PrimaryActionButton onClick={() => setDialog({ entry: null })}>{t('workingTime.templates.add')}</PrimaryActionButton>
          )
        }
      />
      {items.length > 0 && !items.some((row) => row.isFullTime) && (
        <Alert color="yellow" variant="light">
          {t('workingTime.templates.noFullTime')}
        </Alert>
      )}
      <DataGrid<WorktimeTemplateRead>
        ariaLabel={t('workingTime.templates.title')}
        columns={columns}
        rows={rows}
        getRowId={(row) => row.id}
        sort={sort}
        onSortChange={setSort}
        density={density}
        loading={templates.isLoading}
        refetching={templates.isRefetching}
        fetchingNextPage={false}
        hasNextPage={false}
        onLoadMore={() => {}}
        error={templates.isError ? apiRefusalText(t, templates.error, 'workingTime.loadError') : null}
        onRetry={() => void templates.refetch()}
        total={rows.length}
        totalIsEstimate={false}
        isFiltered={false}
        labels={labels}
        columnLayout={columnLayout}
        onColumnLayoutChange={gridPrefs.setColumnLayout}
        toolbar={
          <GridToolbar
            views={[{ id: 'all', label: t('workingTime.templates.all'), count: templates.data ? items.length : null }]}
            activeViewId="all"
            onSelectView={() => {}}
            density={density}
            onDensityChange={setDensity}
            columns={{ registry: columnRegistry, layout: columnLayout, onLayoutChange: gridPrefs.setColumnLayout }}
            onRefresh={() => void templates.refetch()}
            refreshing={templates.isRefetching}
            labels={toolbarLabels}
          />
        }
        emptyState={{
          icon: <CalendarClock size={24} />,
          title: t('workingTime.templates.emptyTitle'),
          description: t('workingTime.templates.empty'),
        }}
        onRowActivate={canWrite ? (row) => setDialog({ entry: row }) : undefined}
        rowActions={
          canWrite
            ? (row) => ({
                edit: [{ label: t('workingTime.edit'), icon: <Pencil size={16} />, onClick: () => setDialog({ entry: row }), shortcut: 'edit' }],
                destructive: [{ label: t('workingTime.delete'), icon: <Trash2 size={16} />, onClick: () => setDeleting(row) }],
              })
            : undefined
        }
      />

      {dialog && (
        <TemplateDialog
          entry={dialog.entry}
          onClose={() => setDialog(closeOnly(dialog))}
          onReload={reload}
          onSave={async (body) => {
            if (dialog.entry) await api.put(`${path}/${dialog.entry.id}`, body, { 'If-Match': String(dialog.entry.version) })
            else await api.post(path, body)
            setDialog(closeOnly(dialog))
            await refresh()
          }}
        />
      )}
      {deleting && (
        <ConfirmDialog
          title={t('workingTime.templates.deleteTitle')}
          body={t(deleting.isFullTime ? 'workingTime.templates.deleteFullTimeBody' : 'workingTime.templates.deleteBody', { name: deleting.name })}
          actionLabel={t('workingTime.delete')}
          fallbackKey="workingTime.saveError"
          onClose={() => setDeleting(closeOnly(deleting))}
          onReload={reload}
          onConfirm={async () => {
            await api.delete(`${path}/${deleting.id}`, { 'If-Match': String(deleting.version) })
            setDeleting(closeOnly(deleting))
            await refresh()
          }}
        />
      )}
    </Stack>
  )
}
