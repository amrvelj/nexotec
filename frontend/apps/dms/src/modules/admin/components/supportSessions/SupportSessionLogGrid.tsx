import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { Headset } from 'lucide-react'
import { Badge, type BadgeTone, type GridColumnDef, type SortSpec } from '@nexotec/ui-kit'
import type { SupportSessionLogEntry } from '../../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { formatDateTime } from '../../../../shared/format'
import { ServedLogGrid } from './ServedLogGrid'

type State = 'running' | 'staff' | 'user' | 'timeout'

const STATE_TONE: Record<State, BadgeTone> = {
  running: 'warning',
  staff: 'slate',
  user: 'slate',
  timeout: 'slate',
}

function stateOf(entry: SupportSessionLogEntry): State {
  return entry.active ? 'running' : (entry.endedBy ?? 'timeout')
}

// The log reads newest first (PR 5's endpoint pages oldest first without a sort).
const NEWEST_FIRST: SortSpec = { field: 'startedAt', direction: 'desc' }
/** KAN-1240: keys of its own — the platform Users page shows the log beside its own grid, whose sort is `sort`. */
const URL_KEYS = { sort: 'sessionSort', filters: 'sessionFilters' }

interface Props {
  gridKey: string
  /** `/dealerships/{id}/support-sessions` or `/platform/support-sessions[?staffUserId=…]`. */
  path: string
  /** The platform-wide view names the Betrieb of each session. */
  showDealership?: boolean
}

/**
 * KAN-221 PR-6 (FR-A-15) — the support-session log: one Betrieb's for its
 * manager, every Betrieb's (or one staff member's) for platform staff. Paged
 * and sorted on the server, newest first by default. Every column sorts there
 * (KAN-947): the state in the order a session passes it (running, ended by
 * staff, by the user, timed out) and the three names as the cells show them,
 * read from their rows when asked, never copied — a sort of the loaded pages
 * alone would misorder the log. The grid itself is `ServedLogGrid`.
 */
export function SupportSessionLogGrid({ gridKey, path, showDealership = false }: Props) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const columns: GridColumnDef<SupportSessionLogEntry>[] = useMemo(() => {
    const stamp = (value: string | null | undefined) => (value ? formatDateTime(value, locale) : '—')
    return [
      {
        id: 'startedAt',
        header: t('supportSessions.log.columns.startedAt'),
        cell: ({ row }) => formatDateTime(row.original.startedAt, locale),
        meta: { pinned: 'left', locked: true, width: 170, sortField: 'startedAt' },
      },
      {
        id: 'state',
        header: t('supportSessions.log.columns.state'),
        cell: ({ row }) => {
          const state = stateOf(row.original)
          return (
            <Badge tone={STATE_TONE[state]} dot>
              {t(`supportSessions.log.state.${state}`)}
            </Badge>
          )
        },
        meta: { width: 190, sortField: 'state' },
      },
      {
        id: 'staff',
        header: t('supportSessions.log.columns.staff'),
        cell: ({ row }) => row.original.staffName,
        meta: { width: 180, sortField: 'staffName' },
      },
      {
        id: 'user',
        header: t('supportSessions.log.columns.user'),
        cell: ({ row }) => row.original.targetUserName,
        meta: { width: 180, sortField: 'targetUserName' },
      },
      ...(showDealership
        ? [
            {
              id: 'dealership',
              header: t('supportSessions.log.columns.dealership'),
              cell: ({ row }: { row: { original: SupportSessionLogEntry } }) => row.original.dealershipName,
              meta: { width: 200, sortField: 'dealershipName' },
            } satisfies GridColumnDef<SupportSessionLogEntry>,
          ]
        : []),
      {
        id: 'reason',
        header: t('supportSessions.log.columns.reason'),
        cell: ({ row }) => row.original.reason,
        meta: { width: 320, sortField: 'reason' },
      },
      {
        id: 'expiresAt',
        header: t('supportSessions.log.columns.expiresAt'),
        cell: ({ row }) => stamp(row.original.expiresAt),
        meta: { width: 170, sortField: 'expiresAt' },
      },
      {
        id: 'endedAt',
        header: t('supportSessions.log.columns.endedAt'),
        cell: ({ row }) => stamp(row.original.endedAt),
        meta: { width: 170, sortField: 'endedAt' },
      },
    ]
  }, [t, locale, showDealership])

  return (
    <ServedLogGrid<SupportSessionLogEntry>
      gridKey={gridKey}
      path={path}
      queryName="support-sessions"
      urlKeys={URL_KEYS}
      newestFirst={NEWEST_FIRST}
      columns={columns}
      texts={{
        all: t('supportSessions.log.views.all'),
        ariaLabel: t('supportSessions.log.ariaLabel'),
        loadError: t('supportSessions.log.loadError'),
        forbiddenTitle: t('supportSessions.log.forbidden.title'),
        forbiddenBody: t('supportSessions.log.forbidden.body'),
      }}
      emptyState={{
        icon: <Headset size={24} />,
        title: t('supportSessions.log.empty.title'),
        description: t('supportSessions.log.empty.description'),
      }}
    />
  )
}
