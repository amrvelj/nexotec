import type { FilterFieldDef, FilterPredicate } from '@nexotec/ui-kit'
import type { GridSchemaRead, LabourTimeUnit, ServiceOrderState } from '../../api/types'
import { filterFieldsFromGridSchema, listQueryFilter } from '../../shared/grid/gridSchema'
import { formatNumber } from '../../shared/format'

type Translate = (key: string, options?: Record<string, unknown>) => string

/** The order page's route (App.tsx). */
export const serviceOrderHref = (id: string) => `/aftersales/orders/${id}`
/** KAN-1266: «Abschluss», the order's own page for what is left before «Rechnungsbereit». */
export const serviceOrderClosingHref = (id: string) => `${serviceOrderHref(id)}/closing`

/** Table 3.1's states, in the order an order passes them (KAN-810). */
export const SERVICE_ORDER_STATES: ServiceOrderState[] = ['draft', 'accepted', 'ready_for_billing', 'cancelled']

/** The states an order can still be changed in (table 3.1: «ready for billing» and «cancelled» are frozen).
 * A mirror of the server's `refuse_frozen`, for disabling an action with its reason — the server decides. */
export const OPEN_STATES: ReadonlySet<ServiceOrderState> = new Set(['draft', 'accepted'])

/** The order list's filter fields (KAN-858): every field of the served grid schema
 * (`GET /v1/service-orders/grid-schema`), with the conditions the endpoint applies —
 * the state with every state the order has (Anto, 2026-11-26; «Rechnungsbereit»
 * since KAN-816). Empty until the schema has arrived: a predicate from a link then
 * waits, it is not dropped (the page sends nothing before the schema). */
export function buildServiceOrderFilterFields(t: Translate, schema: GridSchemaRead | undefined): FilterFieldDef[] {
  return schema ? filterFieldsFromGridSchema(schema, t) : []
}

/**
 * The order list's filters as `GET /v1/service-orders` takes them: one `filter`
 * parameter per predicate, `field:condition[:value]` (KAN-858, as Stock's KAN-461).
 * Every offered field and condition is sent; `architecture/grid-filters-are-applied.test.ts`
 * fails if one is not. The page passes only offered predicates (`offeredPredicates`).
 */
export function applyServiceOrderFilters(params: URLSearchParams, predicates: FilterPredicate[], fields: FilterFieldDef[]): void {
  for (const predicate of predicates) {
    const filter = listQueryFilter(predicate, fields)
    if (filter !== null) params.append('filter', filter)
  }
}

/** A decimal string from the API as a number for display, never for a calculation the server owns. */
export function decimal(value: string | number | null | undefined): number {
  return value === null || value === undefined || value === '' ? 0 : Number(value)
}

/** A labour time as typed, in the unit it was typed in (check 47: «9 AW», «0.75 h»). */
export function formatLabourTime(t: Translate, quantity: string, unit: LabourTimeUnit): string {
  return `${formatNumber(Number(quantity))} ${t(`serviceOrder.timeUnit.${unit}`)}`
}

/** A VAT rate as the API sends it (`8.10`) for a line label: `8.1`. */
export function formatVatRate(rate: string): string {
  return formatNumber(Number(rate))
}
