import type { FilterFieldDef, FilterPredicate } from '@nexotec/ui-kit'
import type { GridSchemaRead } from '../../api/types'
import { filterFieldsFromGridSchema, listQueryFilter } from '../../shared/gridSchema'

type T = (key: string) => string

/** The support-session log's filter fields (KAN-1231): every field of the served grid schema —
 * the Betrieb's own log (`GET /v1/dealerships/{id}/support-sessions/grid-schema`) or the
 * platform-wide one (`GET /v1/platform/support-sessions/grid-schema`) — with the conditions the
 * endpoint applies. Empty until the schema has arrived: the log sends nothing before it. */
export function buildSupportSessionFilterFields(t: T, schema: GridSchemaRead | undefined): FilterFieldDef[] {
  return schema ? filterFieldsFromGridSchema(schema, t) : []
}

/**
 * The log's filters as both log endpoints take them: one `filter` parameter per predicate,
 * `field:condition[:value]` (the list-query layer, ADR-179), beside `staffUserId` on the
 * platform-wide log. Every offered field and condition is sent;
 * `architecture/grid-filters-are-applied.test.ts` fails if one is not.
 */
export function applySupportSessionFilters(params: URLSearchParams, predicates: FilterPredicate[], fields: FilterFieldDef[]): void {
  for (const predicate of predicates) {
    const filter = listQueryFilter(predicate, fields)
    if (filter !== null) params.append('filter', filter)
  }
}

/** Filters from the URL (`sessionFilters`, a JSON list of predicates); none when it is not one. */
export function parseSessionFiltersParam(raw: string | null): FilterPredicate[] {
  if (!raw) return []
  try {
    const parsed: unknown = JSON.parse(raw)
    return Array.isArray(parsed) ? (parsed as FilterPredicate[]) : []
  } catch {
    return []
  }
}
