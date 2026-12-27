import type { FilterFieldDef, FilterPredicate, SalesDealStatus } from '@nexotec/ui-kit'
import type { GridSchemaRead } from '../../api/types'
import { filterFieldsFromGridSchema, listQueryFilter } from '../../shared/grid/gridSchema'

type Translate = (key: string) => string

export function translatedSalesEntityTypeLabel(t: Translate, entityType: 'offer' | 'contract'): string {
  return t(`salesEnums.entityType.${entityType}`)
}

// The grid's ONE shared status column spans both vocabularies (see
// SalesStatusBadge's own docstring) — the i18n key is looked up by the raw
// status string sales_deal actually stores, disambiguated where the two
// vocabularies collide ("open" vs "pending", both German "Offen") only by
// the badge's own fixed tone/label map, never by a second lookup here.
export function translatedSalesDealStatusLabel(t: Translate, status: SalesDealStatus): string {
  return t(`salesEnums.dealStatus.${status}`)
}

/** The Sales list's filter fields (KAN-461 PR-4c): every field of the served grid
 * schema (`GET /v1/sales/deals/grid-schema`), with the conditions the endpoint applies.
 * The status offers the list's four (one «Offen» finds an open offer and a pending
 * contract). Empty until the schema has arrived: a predicate from a link then waits. */
export function buildSalesDealFilterFields(t: Translate, schema: GridSchemaRead | undefined): FilterFieldDef[] {
  return schema ? filterFieldsFromGridSchema(schema, t) : []
}

/**
 * The Sales list's filters as `GET /v1/sales/deals` takes them: one `filter` parameter
 * per predicate, `field:condition[:value]` (the list-query layer, ADR-179), ANDed with the
 * chips and the search. `architecture/grid-filters-are-applied.test.ts` fails if an
 * offered field or condition is not sent. The page passes only offered predicates.
 */
export function applySalesDealFilters(params: URLSearchParams, predicates: FilterPredicate[], fields: FilterFieldDef[]): void {
  for (const predicate of predicates) {
    const filter = listQueryFilter(predicate, fields)
    if (filter !== null) params.append('filter', filter)
  }
}
