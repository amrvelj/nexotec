import { useCallback, useMemo, useState } from 'react'
import { Link2, Plus, Trash2 } from 'lucide-react'
import { Group, Text, TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import {
  DataGrid,
  GridFilterPanel,
  InlineEditField,
  offeredPredicates,
  purple,
  RefusalLine,
  sortRowsInBrowser,
  white,
  type FilterPredicate,
  type GridColumnDef,
} from '@nexotec/ui-kit'
import { useUiPreferencesContext } from '../../../../shared/UiPreferencesContext'
import { formatDate } from '../../../../shared/format'
import type { ContactExternalIdRead } from '../../../../api/types'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { useInlineEditRefusal } from '../../../../shared/useInlineEditRefusal'
import { useDataGridLabels } from '../../../../shared/grid/useDataGridLabels'
import { useGridSortedByLabel } from '../../../../shared/grid/useGridFilterLabels'
import { tabEmptyFiltered } from './tabEmptyFiltered'
import { buildContactExternalIdFilterFields, filterContactExternalIds } from '../../contactOptions'
import { useBrowserTabGrid } from './useBrowserTabGrid'

interface ExternalIdsTabProps {
  externalIds: ContactExternalIdRead[]
  loading: boolean
  error: string | null
  // Write access is platform_admin-only (Contact PRD, D-08) — every other
  // role sees the same list read-only, no add/edit/delete affordances at all.
  canWrite: boolean
  onCreate: (row: { systemName: string; externalId: string }) => Promise<void>
  onUpdate: (id: string, patch: { systemName?: string; externalId?: string }) => Promise<void>
  onDelete: (id: string) => Promise<void>
  locale: string
  /** The toolbar's refresh: the host reads the tab's rows again. */
  onRefresh?: () => void
  refreshing?: boolean
}

/** KAN-1106: the contact's links, read whole, sorted and filtered on every column in the browser
 * («Verknüpft» «ab» / «bis» a day, ADR-389) (ADR-338, ADR-158); filters and sort in the URL as `externalIdsFilters`
 * and `externalIdsSort`, saved views on the toolbar line (ADR-058; KAN-1207). */
export function ExternalIdsTab({ externalIds, loading, error, canWrite, onCreate, onUpdate, onDelete, locale, onRefresh, refreshing }: ExternalIdsTabProps) {
  const { t } = useTranslation()
  const dataGridLabels = useDataGridLabels()
  const errorMessage = (err: unknown): string => apiRefusalText(t, err, 'contactDetail.errors.somethingWentWrong')
  const { describeError } = useInlineEditRefusal()
  const { density } = useUiPreferencesContext()
  const [adding, setAdding] = useState(false)
  const [draftSystem, setDraftSystem] = useState('')
  const [draftExternalId, setDraftExternalId] = useState('')
  const [addError, setAddError] = useState<string | null>(null)
  const [addSaving, setAddSaving] = useState(false)
  const [deletingId, setDeletingId] = useState<string | null>(null)
  const sortedBy = useGridSortedByLabel()
  const filterFields = useMemo(() => buildContactExternalIdFilterFields(t), [t])
  const grid = useBrowserTabGrid(
    { gridKey: 'contact.externalIds', filtersParam: 'externalIdsFilters', sortParam: 'externalIdsSort' },
    filterFields,
    useCallback((stored: FilterPredicate[]) => offeredPredicates(stored, filterFields), [filterFields]),
  )

  const startAdd = () => {
    setDraftSystem('')
    setDraftExternalId('')
    setAddError(null)
    setAdding(true)
  }

  const saveAdd = async () => {
    setAddSaving(true)
    setAddError(null)
    try {
      await onCreate({ systemName: draftSystem, externalId: draftExternalId })
      setAdding(false)
    } catch (err) {
      setAddError(errorMessage(err))
    } finally {
      setAddSaving(false)
    }
  }

  const handleDelete = async (id: string) => {
    setDeletingId(id)
    try {
      await onDelete(id)
    } finally {
      setDeletingId(null)
    }
  }

  const columns: GridColumnDef<ContactExternalIdRead>[] = useMemo(
    () => [
      {
        id: 'systemName',
        header: t('contactDetail.externalIds.columns.system'),
        cell: ({ row }) =>
          canWrite ? (
            <InlineEditField value={row.original.systemName} emptyLabel={t('common.notSet')} editLabel={t('common.editField', { field: t('contactDetail.externalIds.columns.system') })} onSave={(raw) => onUpdate(row.original.id, { systemName: raw })} describeError={describeError} />
          ) : (
            row.original.systemName
          ),
        meta: { sortField: 'systemName', sortValue: (row) => row.systemName },
      },
      {
        id: 'externalId',
        header: t('contactDetail.externalIds.columns.externalId'),
        cell: ({ row }) =>
          canWrite ? (
            <InlineEditField value={row.original.externalId} emptyLabel={t('common.notSet')} editLabel={t('common.editField', { field: t('contactDetail.externalIds.columns.externalId') })} onSave={(raw) => onUpdate(row.original.id, { externalId: raw })} describeError={describeError} />
          ) : (
            row.original.externalId
          ),
        meta: { mono: true, sortField: 'externalId', sortValue: (row) => row.externalId },
      },
      {
        id: 'createdAt',
        header: t('contactDetail.externalIds.columns.linked'),
        cell: ({ row }) => formatDate(row.original.createdAt, locale),
        meta: { align: 'right', sortField: 'createdAt', sortValue: (row) => row.createdAt },
      },
    ],
    [canWrite, onUpdate, describeError, t, locale]
  )
  const { sort, predicates } = grid
  const sortableIds = useMemo(() => new Set(columns.map((c) => c.id as string)), [columns])
  const rows = useMemo(
    () => sortRowsInBrowser(filterContactExternalIds(externalIds, predicates, filterFields, locale), sort, columns, locale),
    [externalIds, predicates, filterFields, sort, columns, locale],
  )

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      {/* KAN-469: Nexotec and the connected OEM/CRM systems write these links
          (PRD-Contacts FR-08); a dealer reads them. Said on the tab, so a
          missing add button reads as a rule, not as a missing feature —
          to the reader only: platform staff hold the add button. */}
      {!canWrite && (
        <Text size="sm" c="dimmed">
          {t('contactDetail.externalIds.maintainedBy')}
        </Text>
      )}
      <DataGrid<ContactExternalIdRead>
        columns={columns}
        rows={rows}
        getRowId={(row) => row.id}
        sort={sort}
        onSortChange={grid.setSort}
        density={density}
        loading={loading}
        fetchingNextPage={false}
        hasNextPage={false}
        onLoadMore={() => {}}
        error={error}
        total={rows.length}
        totalIsEstimate={false}
        isFiltered={predicates.length > 0}
        labels={{ ...dataGridLabels, sortedBy }}
        toolbar={grid.toolbar({ count: loading ? null : externalIds.length, onRefresh, refreshing, sortableIds, panel: (close, fieldId) => <GridFilterPanel fields={filterFields} onClose={close} initialFieldId={fieldId} {...grid.panelProps(sortableIds)} /> })}
        headingFilters={grid.headingFilters(sortableIds)}
        emptyFilteredState={tabEmptyFiltered(t, { icon: <Link2 size={24} />, onClear: grid.clearFilters })}
        emptyState={{
          icon: <Link2 size={24} />,
          title: t('contactDetail.externalIds.emptyState.title'),
          description: t('contactDetail.externalIds.emptyState.description'),
        }}
        rowActions={
          canWrite
            ? (row) => ({
                destructive: [
                  {
                    label: t('contactDetail.externalIds.remove'),
                    icon: <Trash2 size={16} />,
                    onClick: () => void handleDelete(row.id),
                    disabled: deletingId === row.id,
                  },
                ],
              })
            : undefined
        }
      />

      {canWrite &&
        (adding ? (
          <Group
            gap="xs"
            align="flex-end"
            wrap="nowrap"
            onKeyDown={(e) => {
              // KAN-1920: Escape closes this add row, not the contact overlay around it.
              if (e.key !== 'Escape' || e.defaultPrevented) return
              e.preventDefault()
              // While the save is on its way the row stays, as «Abbrechen» waits.
              if (!addSaving) setAdding(false)
            }}
          >
            <TextInput
              label={t('contactDetail.externalIds.systemLabel')}
              value={draftSystem}
              onChange={(e) => setDraftSystem(e.currentTarget.value)}
              autoFocus
              style={{ flex: 1 }}
            />
            <TextInput
              label={t('contactDetail.externalIds.externalIdLabel')}
              value={draftExternalId}
              onChange={(e) => setDraftExternalId(e.currentTarget.value)}
              style={{ flex: 1 }}
            />
            <button
              type="button"
              onClick={() => void saveAdd()}
              disabled={addSaving || !draftSystem || !draftExternalId}
              style={{ fontSize: 12, fontWeight: 600, color: white, backgroundColor: purple[6], border: 'none', borderRadius: 6, padding: '8px 12px', cursor: 'pointer' }}
            >
              {t('contactDetail.externalIds.save')}
            </button>
            <button
              type="button"
              onClick={() => setAdding(false)}
              disabled={addSaving}
              style={{ fontSize: 12, fontWeight: 600, background: 'none', border: 'none', cursor: 'pointer', padding: '8px 4px' }}
            >
              {t('contactDetail.externalIds.cancel')}
            </button>
          </Group>
        ) : (
          <button
            type="button"
            onClick={startAdd}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: 4,
              alignSelf: 'flex-start',
              fontSize: 12,
              fontWeight: 600,
              color: purple[6],
              background: 'none',
              border: 'none',
              cursor: 'pointer',
              padding: 0,
            }}
          >
            <Plus size={14} />
            {t('contactDetail.externalIds.add')}
          </button>
        ))}
      {addError && <RefusalLine text={addError} />}
    </div>
  )
}
