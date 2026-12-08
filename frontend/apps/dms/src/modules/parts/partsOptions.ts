import type { FilterFieldDef, FilterPredicate } from '@nexotec/ui-kit'
import { ApiError } from '../../api/client'
import type { AreaSettingsRead, GridSchemaRead, PriceEntry } from '../../api/types'
import { filterFieldsFromGridSchema, listQueryFilter } from '../../shared/gridSchema'
import { formatCurrencyChf } from '../../utils/format'

type Translate = (key: string, options?: Record<string, unknown>) => string

/**
 * «Teile» (KAN-963; slice 2, decision 185): one sidebar entry with a tab bar, one address per tab.
 * A tab appears when its screen ships — the articles (T2) now; «Teile heute» (KAN-969), «Zu
 * bestellen» (KAN-1006), «Bestellungen» (KAN-966), «Teile ohne Auftrag» and «Rücksendungen»
 * (KAN-967) with their tickets, «Lieferanten» (T14) with this ticket's next pull request.
 * The area is Aftersales' (ADR-258): the module switch «Parts» only adds shelf work.
 */
export const PARTS_PATH = '/parts'

export const PARTS_TABS = [
  { id: 'articles', labelKey: 'parts.tabs.articles' },
  { id: 'suppliers', labelKey: 'parts.tabs.suppliers' },
] as const

export type PartsTab = (typeof PARTS_TABS)[number]['id']

export const partsTabPath = (tab: PartsTab) => `${PARTS_PATH}/${tab}`

/** The article's page (T3). */
export const articleHref = (id: string) => `${PARTS_PATH}/articles/${id}`
/** T15, the supplier: addressed by his contact's id (Parts' own row may not exist yet). */
export const supplierHref = (contactId: string) => `${PARTS_PATH}/suppliers/${contactId}`
/** The contact itself, where his address and people are (T14's note). */
export const contactHref = (contactId: string) => `/contacts/${contactId}`

/** A list's read refused by the rights (403): said as the app's refusal, never as a failed load,
 * and with no retry that would be refused again (KAN-1078). */
export const isRefused = (error: unknown): boolean => error instanceof ApiError && error.status === 403

/** A query's `retry`: a refusal is final, so it is said at once instead of after three tries with
 * back-off (about seven seconds of loading rows for a technician on «Teile»); anything else is
 * tried three times, as TanStack Query's default does (KAN-1078). */
export const retryUnlessRefused = (failureCount: number, error: unknown): boolean => !isRefused(error) && failureCount < 3

/** A price per unit as every CHF amount reads (ADR-076, `ui-formats.md`): `CHF 12'500.00`, as the
 * order's lines show theirs. The API keeps it to four decimals (`Numeric(12,4)`, ADR-261); whether
 * an article's page should show sub-Rappen digits is open with Anto (the ticket's callout). */
export function formatUnitPrice(amount: string): string {
  return formatCurrencyChf(Number(amount))
}

/** A stored price (four decimals, ADR-261) as an input shows it: to the Rappen, rounded as
 * `formatUnitPrice` rounds it, so T4 starts from the figure T3 shows (open question 2). */
export function priceToRappen(amount: string): string {
  return (Math.round(Number(amount) * 100) / 100).toFixed(2)
}

/** A decimal for the API as a string (ADR-217), never a JSON number; empty is none. */
export function decimalOrNull(value: string | number | null | undefined): string | null {
  return value === '' || value === null || value === undefined ? null : String(value)
}

/** A stored quantity (`Numeric(12,3)`, «60.000») as a person writes it: «60», «0.5». */
export function plainQuantity(value: string): string {
  return value.includes('.') ? value.replace(/0+$/, '').replace(/\.$/, '') : value
}

/** T2's chips that exist before the shelf has stock (KAN-963): «Unter Minimum» and «Bestand
 * prüfen» come with what they count (KAN-965). The server works each out. */
export const ARTICLE_CHIPS = ['without_stock', 'unchecked', 'list_price_old', 'inactive'] as const
export type ArticleChip = (typeof ARTICLE_CHIPS)[number]

/** The articles list's filter fields: every field of the served grid schema
 * (`GET …/parts/articles/grid-schema`), with the conditions the endpoint applies. Empty until the
 * schema has arrived. */
export function buildArticleFilterFields(t: Translate, schema: GridSchemaRead | undefined): FilterFieldDef[] {
  return schema ? filterFieldsFromGridSchema(schema, t) : []
}

/** The articles list's filters as `GET …/parts/articles` takes them: one `filter` parameter per
 * predicate, `field:condition[:value]`. `architecture/grid-filters-are-applied.test.ts` fails if
 * an offered field or condition is not sent. */
export function applyArticleFilters(params: URLSearchParams, predicates: FilterPredicate[], fields: FilterFieldDef[]): void {
  for (const predicate of predicates) {
    const filter = listQueryFilter(predicate, fields)
    if (filter !== null) params.append('filter', filter)
  }
}

/** P7 `parts.prices_entered` in force at a location (ruling 189; ruling 175: the location's own
 * value, else the Betrieb's), as the settings store serves it; null where it is not set — the API
 * then refuses a list price or a price by hand, and says so. A value that no longer fits its
 * declaration reads as not set (`fitsDeclaration`). */
export function pricesEnteredAt(area: AreaSettingsRead | undefined, locationId: string | null): PriceEntry | null {
  const setting = area?.settings.find((item) => item.declaration.key === 'parts.prices_entered')
  if (!setting) return null
  const own = setting.locations.find((slot) => slot.locationId === locationId)
  const slot = own && own.isSet && own.fitsDeclaration ? own : setting.dealership
  const choice = slot.isSet && slot.fitsDeclaration ? slot.value?.choice : null
  return choice === 'net' || choice === 'gross' ? choice : null
}
