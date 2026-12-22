import { type BrowserFilterValue, type FilterFieldDef, type FilterPredicate, filterRowsInBrowser } from '@nexotec/ui-kit'
import type { AreaSettingsRead, GridSchemaRead, PartsSupplierRead, PartWithoutOrderRead, PriceEntry } from '../../api/types'
import { filterFieldsFromGridSchema, listQueryFilter } from '../../shared/gridSchema'
import { formatCurrencyChf } from '../../utils/format'

type Translate = (key: string, options?: Record<string, unknown>) => string

/**
 * «Teile» (KAN-963; slice 2, decision 185): one sidebar entry with a tab bar, one address per tab.
 * A tab appears when its screen ships — the articles (T2), «Teile ohne Auftrag» (T11, KAN-1006) and
 * the suppliers (T14) now; «Teile heute» (KAN-969), «Zu bestellen» and «Bestellungen» (KAN-967) and
 * «Rücksendungen» (KAN-966) with their tickets.
 * The area is Aftersales' (ADR-258): the module switch «Parts» only adds shelf work.
 */
export const PARTS_PATH = '/parts'

export const PARTS_TABS = [
  { id: 'articles', labelKey: 'parts.tabs.articles' },
  // KAN-1006 PR-2: T11, the list «Teile ohne Auftrag» — before «Lieferanten», in section 3.17's order.
  { id: 'without-order', labelKey: 'parts.tabs.withoutOrder' },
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
 * value, else the Betrieb's, else what «not set» acts as — «inkl. MWST», KAN-1268), as the
 * settings store serves it; null only while the settings have not arrived. A value that no longer
 * fits its declaration reads as not set (`fitsDeclaration`). */
export function pricesEnteredAt(area: AreaSettingsRead | undefined, locationId: string | null): PriceEntry | null {
  const setting = area?.settings.find((item) => item.declaration.key === 'parts.prices_entered')
  if (!setting) return null
  const own = setting.locations.find((slot) => slot.locationId === locationId)
  const slot = own && own.isSet && own.fitsDeclaration ? own : setting.dealership
  const choice =
    slot.isSet && slot.fitsDeclaration
      ? slot.value?.choice
      : setting.declaration.whenNotSet === 'acts_as'
        ? setting.declaration.actsAs?.choice
        : null
  return choice === 'net' || choice === 'gross' ? choice : null
}

/** A decimal string or number as a whole count of `10^-places`, or null when it has more places
 * or is no plain decimal. */
function scaled(value: string | number, places: number): bigint | null {
  const written = String(value).trim()
  const match = /^(\d+)(?:\.(\d*))?$/.exec(written)
  if (!match || (match[2] ?? '').length > places) return null
  return BigInt(match[1] + (match[2] ?? '').padEnd(places, '0'))
}

/** KAN-1268: the figure on the other side of a price typed on `side`, in CHF to the Rappen, half
 * up — worked out exactly as the server keeps it (`core.money.Price` and `to_rappen`), so the
 * preview names the stored figure. Null without a VAT rate or a plain figure (at most four
 * decimals, the rate at most two). */
export function otherSide(amount: string | number, side: PriceEntry, vatRate: string | null | undefined): number | null {
  if (vatRate == null) return null
  const typed = scaled(amount, 4)
  const rate = scaled(vatRate, 2)
  if (typed === null || rate === null) return null
  // In Rappen: typed/10^4 CHF × (1 + rate/10^4) × 100, or ÷ for the net side.
  const factor = 10000n + rate
  const [num, den] = side === 'net' ? [typed * factor, 1000000n] : [typed * 10000n, factor * 100n]
  const rappen = (2n * num + den) / (2n * den)
  return Number(rappen) / 100
}

/** T11's text fields (KAN-1006 PR-2): every column but the figures and the date. */
const WITHOUT_ORDER_TEXT_FIELDS = [
  ['articleNumber', 'parts.withoutOrder.columns.article'],
  ['articleName', 'parts.withoutOrder.columns.articleName'],
  ['purchaseOrderNumber', 'parts.withoutOrder.columns.purchaseOrder'],
  ['supplierName', 'parts.withoutOrder.columns.supplier'],
  ['cameWithOrderNumber', 'parts.withoutOrder.columns.cameWith'],
  ['locationName', 'parts.withoutOrder.columns.location'],
] as const

/** T11's filter fields: one per text column, and the quantity, with only the conditions
 * `filterPartsWithoutOrder` applies (ADR-338). */
export function buildWithoutOrderFilterFields(t: Translate): FilterFieldDef[] {
  return [
    ...WITHOUT_ORDER_TEXT_FIELDS.map(([id, key]): FilterFieldDef => ({ id, label: t(key), type: 'text', conditions: ['contains', 'equals', 'notEquals'] })),
    { id: 'quantity', label: t('parts.withoutOrder.columns.quantity'), type: 'number', numberFormat: 'ungrouped', conditions: ['equals', 'atLeast', 'atMost'] },
  ]
}

/** T11 reads the Betrieb's list whole (it is short) and filters it where it sorts, in the browser
 * (ADR-338); registered in `architecture/grid-filters-are-applied.test.ts`. */
export function filterPartsWithoutOrder(
  rows: readonly PartWithoutOrderRead[],
  predicates: FilterPredicate[],
  fields: FilterFieldDef[],
  locale?: string,
): PartWithoutOrderRead[] {
  const offered = new Set(fields.map((field) => field.id))
  const valueOf = (row: PartWithoutOrderRead, fieldId: string): BrowserFilterValue => {
    if (!offered.has(fieldId)) return undefined
    if (fieldId === 'quantity') return row.quantity === '' ? undefined : Number(row.quantity)
    return row[fieldId as keyof PartWithoutOrderRead] as BrowserFilterValue
  }
  return filterRowsInBrowser(rows, predicates, valueOf, locale)
}

/** T14's text fields (KAN-1070): every column but the two day counts, labelled as the columns are. */
const SUPPLIER_TEXT_FIELDS = [
  ['name', 'parts.suppliers.columns.name'],
  ['accountNumber', 'parts.supplier.accountNumber'],
  ['orderCutoff', 'parts.supplier.orderCutoff'],
  ['deliveryTimes', 'parts.supplier.deliveryTimes'],
  ['shopUrl', 'parts.supplier.shopUrl'],
  ['orderEmail', 'parts.supplier.orderEmail'],
] as const
const SUPPLIER_DAY_FIELDS = [
  ['returnDays', 'parts.supplier.returnDays'],
  ['oldPartsReturnDays', 'parts.supplier.oldPartsReturnDays'],
] as const

/** T14 «Lieferanten»'s filter fields (KAN-1070; every column filterable, Anto 2026-10-26): one per
 * column, keyed by the column id, with only the conditions `filterSuppliers` applies. */
export function buildSupplierFilterFields(t: Translate): FilterFieldDef[] {
  return [
    ...SUPPLIER_TEXT_FIELDS.map(([id, key]): FilterFieldDef => ({ id, label: t(key), type: 'text', conditions: ['contains', 'equals', 'notEquals'] })),
    ...SUPPLIER_DAY_FIELDS.map(([id, key]): FilterFieldDef => ({
      id,
      label: t(key),
      type: 'number',
      numberFormat: 'ungrouped',
      conditions: ['equals', 'atLeast', 'atMost'],
    })),
  ]
}

/** T14 reads its suppliers whole and sorts them in the browser (ADR-158), so it filters them there
 * too (ADR-338): the predicates `offeredPredicates` kept, applied to the rows by the kit's
 * `filterRowsInBrowser`. `architecture/grid-filters-are-applied.test.ts` runs every offered field
 * and condition through it. */
export function filterSuppliers(
  rows: readonly PartsSupplierRead[],
  predicates: FilterPredicate[],
  fields: FilterFieldDef[],
  locale?: string,
): PartsSupplierRead[] {
  const offered = new Set(fields.map((field) => field.id))
  const valueOf = (row: PartsSupplierRead, fieldId: string): BrowserFilterValue =>
    offered.has(fieldId) ? (row[fieldId as keyof PartsSupplierRead] as BrowserFilterValue) : undefined
  return filterRowsInBrowser(rows, predicates, valueOf, locale)
}
