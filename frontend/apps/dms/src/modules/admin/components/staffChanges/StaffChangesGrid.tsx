import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { Building2 } from 'lucide-react'
import type { GridColumnDef, SortSpec } from '@nexotec/ui-kit'
import type { StaffChangeRead } from '../../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { formatDateTime } from '../../../../shared/format'
import { ServedLogGrid } from '../supportSessions/ServedLogGrid'
import { staffChangeSubject, staffChangeTexts } from './staffChangeText'

const NEWEST_FIRST: SortSpec = { field: 'createdAt', direction: 'desc' }
/** Beside the support-session log on one page: keys of its own. */
const URL_KEYS = { sort: 'changeSort', filters: 'changeFilters' }

/**
 * KAN-914 (D-A-54) — «Änderungen durch Nexotec»: every write a Nexotec employee made in this Betrieb's
 * Verwaltung, for its Betriebs-Admin — when, who, where, what, and the reason where one was stated. Read
 * from the audit log. «Eintrag» and «Was» are worked out per row and neither sort nor filter
 * (`staff_change_grid.py` says why).
 */
export function StaffChangesGrid({ dealershipId }: { dealershipId: string }) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const columns: GridColumnDef<StaffChangeRead>[] = useMemo(
    () => [
      {
        id: 'createdAt',
        header: t('staffChanges.columns.createdAt'),
        cell: ({ row }) => formatDateTime(row.original.createdAt, locale),
        meta: { pinned: 'left', locked: true, width: 145, sortField: 'createdAt' },
      },
      {
        id: 'staffName',
        header: t('staffChanges.columns.staffName'),
        cell: ({ row }) => row.original.staffName,
        meta: { width: 175, sortField: 'staffName' },
      },
      {
        id: 'area',
        header: t('staffChanges.columns.area'),
        cell: ({ row }) => t(`staffChanges.area.${row.original.area}`),
        meta: { width: 145, sortField: 'area' },
      },
      {
        id: 'kind',
        header: t('staffChanges.columns.kind'),
        cell: ({ row }) => t(`staffChanges.kind.${row.original.kind}`),
        meta: { width: 105, sortField: 'kind' },
      },
      {
        id: 'subject',
        header: t('staffChanges.columns.subject'),
        cell: ({ row }) => staffChangeSubject(t, row.original),
        meta: { width: 130 },
      },
      {
        id: 'changes',
        header: t('staffChanges.columns.changes'),
        cell: ({ row }) => staffChangeTexts(t, i18n, row.original, locale).join(' · ') || '—',
        meta: { width: 240 },
      },
      {
        id: 'reason',
        header: t('staffChanges.columns.reason'),
        cell: ({ row }) => row.original.reason ?? '—',
        meta: { width: 200, sortField: 'reason' },
      },
    ],
    [t, i18n, locale],
  )

  return (
    <ServedLogGrid<StaffChangeRead>
      gridKey="staffChanges"
      path={`/dealerships/${dealershipId}/staff-changes`}
      queryName="staff-changes"
      urlKeys={URL_KEYS}
      newestFirst={NEWEST_FIRST}
      columns={columns}
      texts={{
        all: t('staffChanges.views.all'),
        ariaLabel: t('staffChanges.ariaLabel'),
        loadError: t('staffChanges.loadError'),
        forbiddenTitle: t('staffChanges.forbidden.title'),
        forbiddenBody: t('staffChanges.forbidden.body'),
      }}
      emptyState={{
        icon: <Building2 size={24} />,
        title: t('staffChanges.empty.title'),
        description: t('staffChanges.empty.description'),
      }}
    />
  )
}
