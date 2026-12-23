import { offeredPredicates, type FilterFieldDef, type FilterPredicate } from '@nexotec/ui-kit'

/** The stock list's standard views, its tabs (KAN-1205, UIR-02; Anto, 22.12.2026, answer 3 «A»). */
export type StockViewId = 'all' | 'purchaseOpen' | 'noPrice' | 'longInStock'

/** «Lange an Lager» from this day on: PRD-Stock's red bucket starts at 121 (Anto, answer 3). */
export const LONG_IN_STOCK_DAYS = 121

interface StockViewDef {
  id: StockViewId
  /** `stockList.views.<labelKey>`. */
  labelKey: StockViewId
  /** The view's filters, each `[fieldId, condition, value]`; «Alle» holds none. */
  filters: [string, string, number?][]
}

const STOCK_VIEWS: StockViewDef[] = [
  { id: 'all', labelKey: 'all', filters: [] },
  // No purchase date: the car is not bought yet.
  { id: 'purchaseOpen', labelKey: 'purchaseOpen', filters: [['purchaseDate', 'isEmpty']] },
  // No sale price.
  { id: 'noPrice', labelKey: 'noPrice', filters: [['effectivePrice', 'isEmpty']] },
  { id: 'longInStock', labelKey: 'longInStock', filters: [['daysInStock', 'atLeast', LONG_IN_STOCK_DAYS]] },
]

export interface StockView {
  id: StockViewId
  labelKey: StockViewId
  predicates: FilterPredicate[]
}

/**
 * The standard views the grid can apply: a view is a set of filters (ADR-058), so one whose filter
 * the served schema does not offer is left out (ADR-102), never shown as a tab that filters nothing.
 */
export function stockViews(fields: FilterFieldDef[]): StockView[] {
  return STOCK_VIEWS.flatMap((view) => {
    const predicates: FilterPredicate[] = view.filters.flatMap(([fieldId, condition, value]) => {
      const field = fields.find((f) => f.id === fieldId)
      return field ? [{ id: `${view.id}:${fieldId}`, fieldId, type: field.type, condition, ...(value !== undefined ? { value } : {}) }] : []
    })
    const offered = offeredPredicates(predicates, fields)
    return offered.length === view.filters.length ? [{ id: view.id, labelKey: view.labelKey, predicates: offered }] : []
  })
}

const key = (p: FilterPredicate) =>
  JSON.stringify([p.fieldId, p.condition, p.value ?? null, p.valueTo ?? null, p.days ?? null, [...(p.values ?? [])].sort()])

/** The standard view whose filters are exactly these, or `null`: the tab shown as current. */
export function stockViewOf(predicates: FilterPredicate[], views: StockView[]): StockViewId | null {
  const held = predicates.map(key).sort().join('|')
  return views.find((view) => view.predicates.map(key).sort().join('|') === held)?.id ?? null
}
