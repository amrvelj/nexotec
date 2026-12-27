import type { FilterFieldDef, FilterPredicate } from '@nexotec/ui-kit'
import { filterFieldsFromGridSchema, listQueryFilter } from '../../shared/grid/gridSchema'
import type { CatalogueMatchStatus, GridSchemaRead, VehicleIdentifierKind, VehicleListItem } from '../../api/types'

type Translate = (key: string) => string

// KAN-461 PR-3 (ADR-179): the Vehicles grid on the shared list-query layer —
// its filter fields, conditions and sortable headers are the served schema's
// (`GET /v1/vehicle-mdm/grid-schema`), never a hand list. The Kontrollschild is
// one of them since KAN-1168 (Anto, 2026-12-15): each car's current plate in the
// caller's group's register, filtered in any spelling; the search box still
// resolves an exact plate to its car.

/** The Vehicles grid's filter fields: every field the endpoint's served grid
 * schema lists, with the conditions it applies. Empty until the schema has
 * arrived — a predicate from a link then waits, it is not dropped (the page
 * reads only once it has the schema). */
export function buildVehicleFilterFields(t: Translate, schema: GridSchemaRead | undefined): FilterFieldDef[] {
  return schema ? filterFieldsFromGridSchema(schema, t).filter((field) => (field.conditions ?? []).length > 0) : []
}

/** FilterPredicate[] → `/vehicle-mdm/search`'s `filter` parameters, one per
 * predicate (`field:op[:value]`). Every field and condition
 * `buildVehicleFilterFields` offers is sent;
 * `architecture/grid-filters-are-applied.test.ts` fails if one is not. The
 * page passes only offered predicates (`offeredPredicates`). */
export function applyVehicleFilters(params: URLSearchParams, predicates: FilterPredicate[], fields: FilterFieldDef[]): void {
  for (const predicate of predicates) {
    const filter = listQueryFilter(predicate, fields)
    if (filter !== null) params.append('filter', filter)
  }
}

export function translatedVehicleStatusLabel(t: Translate, status: VehicleListItem['vehicleStatus']): string {
  return t(`vehiclesList.status.${status}`)
}

export function translatedMatchStatusLabel(t: Translate, status: CatalogueMatchStatus): string {
  return t(`vehiclesList.matchStatus.${status}`)
}

export function translatedIdentifierKindLabel(t: Translate, kind: VehicleIdentifierKind): string {
  return t(`vehiclesList.identifierKind.${kind}`)
}

/** The order a provider text falls back through when the UI language has none. */
const PROVIDER_TEXT_FALLBACK = ['de', 'fr', 'it', 'en'] as const

/**
 * The provider's equipment text (ADR-044: shown as delivered, never
 * translated) in the user's UI language; a language it left empty falls back
 * to German, French, Italian, English, then whichever language it did deliver.
 * Null when it delivered none.
 */
export function providerAusstattungText(texts: Record<string, string> | null | undefined, uiLanguage: string): string | null {
  if (!texts) return null
  const own = uiLanguage.slice(0, 2).toLowerCase()
  for (const code of [own, ...PROVIDER_TEXT_FALLBACK]) {
    const text = texts[code]?.trim()
    if (text) return text
  }
  return Object.values(texts).find((text) => text?.trim())?.trim() ?? null
}

/** An equipment list (ADR-062) as one cell: its values joined, null when it has none. */
export function joinedValues(values: string[] | null | undefined): string | null {
  const present = (values ?? []).filter((value) => value.trim() !== '')
  return present.length > 0 ? present.join(', ') : null
}
