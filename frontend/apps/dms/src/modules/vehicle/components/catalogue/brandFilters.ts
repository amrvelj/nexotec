import { type BrowserFilterValue, type FilterFieldDef, type FilterPredicate, filterRowsInBrowser } from '@nexotec/ui-kit'
import type { BrandRead } from '../../../../api/types'
import { wallClockIn } from '../../../../shared/format'

/** KAN-1207 (UIR-04): every column of the brands list filters (Anto, 2026-10-26), keyed by its column id, with only
 * the conditions `filterBrands` applies — the name and the code as text, the two stamps by «ab» / «bis». */
export function buildBrandFilterFields(t: (key: string) => string): FilterFieldDef[] {
  const text = (id: string): FilterFieldDef => ({ id, label: t(`brandsAdmin.columns.${id}`), type: 'text', conditions: ['contains', 'equals', 'notEquals'] })
  const day = (id: string): FilterFieldDef => ({ id, label: t(`brandsAdmin.columns.${id}`), type: 'date', conditions: ['onOrAfter', 'onOrBefore'] })
  return [text('displayName'), text('code'), day('updatedAt'), day('createdAt')]
}

/** An instant's calendar day in Europe/Zurich, the day its cell shows (ADR-389). */
function zurichDay(value: string | null | undefined): string | null {
  return value ? wallClockIn(value, 'Europe/Zurich').date : null
}

/** The brands are read whole, page by page, and sorted in the browser (ADR-158), so they filter there too (ADR-338):
 * each field reads what its cell shows, the two stamps by their day in Europe/Zurich.
 * `architecture/grid-filters-are-applied.test.ts` runs every offered field and condition through it. */
export function filterBrands(rows: readonly BrandRead[], predicates: FilterPredicate[], fields: FilterFieldDef[], locale?: string): BrandRead[] {
  const read: Record<string, (brand: BrandRead) => BrowserFilterValue> = {
    displayName: (brand) => brand.displayName,
    code: (brand) => brand.code,
    updatedAt: (brand) => zurichDay(brand.updatedAt),
    createdAt: (brand) => zurichDay(brand.createdAt),
  }
  const offered = new Set(fields.map((field) => field.id))
  const valueOf = (brand: BrandRead, fieldId: string): BrowserFilterValue => (offered.has(fieldId) && read[fieldId] ? read[fieldId](brand) : undefined)
  return filterRowsInBrowser(rows, predicates, valueOf, locale)
}
