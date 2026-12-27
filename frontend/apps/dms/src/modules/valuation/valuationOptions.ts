import type { FilterFieldDef, FilterPredicate, ValuationStatus } from '@nexotec/ui-kit'
import type { GridSchemaRead } from '../../api/types'
import { filterFieldsFromGridSchema, listQueryFilter } from '../../shared/grid/gridSchema'

type Translate = (key: string) => string

// The derived valuation status (draft | valid | expired | used) in the UI
// language — ValuationStatusBadge carries a tone only (KAN-334).
export function translatedValuationStatusLabel(t: Translate, status: ValuationStatus): string {
  return t(`valuationEnums.status.${status}`)
}

/** The valuation list's filter fields (KAN-461 PR-4a): every field of the served
 * grid schema (`GET /v1/valuations/grid-schema`), with the conditions the endpoint
 * applies. Empty until the schema has arrived: a predicate from a link then waits,
 * it is not dropped (the page sends nothing before the schema). */
export function buildValuationFilterFields(t: Translate, schema: GridSchemaRead | undefined): FilterFieldDef[] {
  return schema ? filterFieldsFromGridSchema(schema, t) : []
}

/**
 * The valuation list's filters as `GET /v1/valuations` takes them: one `filter`
 * parameter per predicate, `field:condition[:value]` (the list-query layer, ADR-179).
 * Every offered field and condition is sent; `architecture/grid-filters-are-applied.test.ts`
 * fails if one is not. The page passes only offered predicates (`offeredPredicates`).
 */
export function applyValuationFilters(params: URLSearchParams, predicates: FilterPredicate[], fields: FilterFieldDef[]): void {
  for (const predicate of predicates) {
    const filter = listQueryFilter(predicate, fields)
    if (filter !== null) params.append('filter', filter)
  }
}
