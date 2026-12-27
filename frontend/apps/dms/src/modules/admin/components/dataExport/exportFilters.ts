import { type BrowserFilterValue, type FilterFieldDef, type FilterPredicate, filterRowsInBrowser } from '@nexotec/ui-kit'
import type { ExportJobKind, ExportJobStatus, ExportRead } from '../../../../api/types'
import { wallClockIn } from '../../../../shared/format'

// Every value of the two enums, held complete by the compiler: a new status or kind is offered as soon as the API has it.
const STATUS_SET: Record<ExportJobStatus, true> = { requested: true, ready: true, failed: true, expired: true }
const KIND_SET: Record<ExportJobKind, true> = { self_service: true, archive: true }
export const EXPORT_STATUSES = Object.keys(STATUS_SET) as ExportJobStatus[]
export const EXPORT_KINDS = Object.keys(KIND_SET) as ExportJobKind[]

/** Each column's label key under `dataExport.columns` (two predate their column ids). */
const LABEL_KEY: Record<string, string> = {
  createdAt: 'requestedAt',
  kind: 'kind',
  reason: 'reason',
  status: 'status',
  producedAt: 'producedAt',
  downloadExpiresAt: 'downloadExpiresAt',
  byteSize: 'size',
  acknowledgedAt: 'acknowledgedAt',
}

/** KAN-1207 (UIR-04): every column of the exports list filters (Anto, 2026-10-26), keyed by its column id, with only
 * the conditions `filterExports` applies — the four stamps by «ab» / «bis», the status and the kind as a choice, the
 * reason as text, the size as a number. The kind and the reason are columns on the platform's page only (`showKind`). */
export function buildExportFilterFields(t: (key: string) => string, showKind: boolean): FilterFieldDef[] {
  const label = (id: string) => t(`dataExport.columns.${LABEL_KEY[id]}`)
  const day = (id: string): FilterFieldDef => ({ id, label: label(id), type: 'date', conditions: ['onOrAfter', 'onOrBefore'] })
  return [
    day('createdAt'),
    ...(showKind
      ? [
          {
            id: 'kind', label: label('kind'), type: 'select', conditions: ['is', 'isNot'],
            options: EXPORT_KINDS.map((value) => ({ value, label: t(`dataExport.kind.${value}`) })),
          } satisfies FilterFieldDef,
          { id: 'reason', label: label('reason'), type: 'text', conditions: ['contains', 'equals', 'notEquals'] } satisfies FilterFieldDef,
        ]
      : []),
    {
      id: 'status', label: label('status'), type: 'select', conditions: ['is', 'isNot'],
      options: EXPORT_STATUSES.map((value) => ({ value, label: t(`dataExport.status.${value}`) })),
    },
    day('producedAt'),
    day('downloadExpiresAt'),
    // In megabytes, the unit the cell shows sizes in (`formatByteSize`), named in the label: a size typed is never bytes.
    { id: 'byteSize', label: t('dataExport.filters.sizeMb'), type: 'number', numberFormat: 'grouped', conditions: ['atLeast', 'atMost', 'between'] },
    day('acknowledgedAt'),
  ]
}

/** A size in megabytes as the cell rounds it: binary megabytes, one decimal (`formatByteSize`). */
export function sizeInMb(bytes: number | null): number | null {
  return bytes === null ? null : Math.round((bytes / (1024 * 1024)) * 10) / 10
}

/** An instant's calendar day in Europe/Zurich (ADR-389). */
function zurichDay(value: string | null | undefined): string | null {
  return value ? wallClockIn(value, 'Europe/Zurich').date : null
}

/** The exports of a Betrieb are read whole and sorted in the browser (ADR-158), so they filter there too (ADR-338):
 * each field reads what its cell shows — «Download bis» only while the export is ready, the stamps by their day in
 * Europe/Zurich. `architecture/grid-filters-are-applied.test.ts` runs every offered field and condition through it. */
export function filterExports(rows: readonly ExportRead[], predicates: FilterPredicate[], fields: FilterFieldDef[], locale?: string): ExportRead[] {
  const read: Record<string, (row: ExportRead) => BrowserFilterValue> = {
    createdAt: (row) => zurichDay(row.createdAt),
    kind: (row) => row.kind,
    reason: (row) => row.reason,
    status: (row) => row.status,
    producedAt: (row) => zurichDay(row.producedAt),
    downloadExpiresAt: (row) => (row.status === 'ready' ? zurichDay(row.downloadExpiresAt) : null),
    byteSize: (row) => sizeInMb(row.byteSize),
    acknowledgedAt: (row) => zurichDay(row.acknowledgedAt),
  }
  const offered = new Set(fields.map((field) => field.id))
  const valueOf = (row: ExportRead, fieldId: string): BrowserFilterValue => (offered.has(fieldId) && read[fieldId] ? read[fieldId](row) : undefined)
  return filterRowsInBrowser(rows, predicates, valueOf, locale)
}
