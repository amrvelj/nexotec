import type { FilterFieldDef, FilterPredicate } from '@nexotec/ui-kit'
import type { GridSchemaRead } from '../../api/types'
import { filterFieldsFromGridSchema, listQueryFilter } from '../../shared/gridSchema'
import { formatNumber } from '../../utils/format'

type Translate = (key: string, options?: Record<string, unknown>) => string

/**
 * «Teile» (KAN-963; slice 2, decision 185): one sidebar entry with a tab bar, one address per tab.
 * A tab appears when its screen ships — the articles (T2) now; «Teile heute» (KAN-969), «Zu
 * bestellen» (KAN-1006), «Bestellungen» (KAN-966), «Teile ohne Auftrag» and «Rücksendungen»
 * (KAN-967) with their tickets, «Lieferanten» (T14) with this ticket's next pull request.
 * The area is Aftersales' (ADR-258): the module switch «Parts» only adds shelf work.
 */
export const PARTS_PATH = '/parts'

export const PARTS_TABS = [{ id: 'articles', labelKey: 'parts.tabs.articles' }] as const

export type PartsTab = (typeof PARTS_TABS)[number]['id']

export const partsTabPath = (tab: PartsTab) => `${PARTS_PATH}/${tab}`

/** The article's page (T3). */
export const articleHref = (id: string) => `${PARTS_PATH}/articles/${id}`

/** A price per unit as the API keeps it (`Numeric(12,4)`, ADR-261): the Rappen, or four decimals
 * where it has sub-Rappen digits (a clip at CHF 0.4250) — never rounded on screen; the Rappen
 * comes only at the edge, on a line (ADR-260 (6)). */
export function formatUnitPrice(amount: string): string {
  const value = Number(amount)
  const subRappen = Math.round(value * 100) !== value * 100
  return `CHF ${formatNumber(value, subRappen ? 4 : 2)}`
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
