import type { FilterFieldDef, FilterPredicate } from '@nexotec/ui-kit'
import type { CatalogueBrowseMode, CatalogueFacetsRead, GridSchemaRead } from '../../api/types'
import { filterFieldsFromGridSchema, listQueryFilter } from '../../shared/grid/gridSchema'

/** The catalogue's mode. On the browse page it only sets the default of
 * «Nur aktuelle Modelle» (PRD `NurNeue`; KAN-932): on in `build`, off in
 * `record`. The switch beside it says what it does, so the mode carries no
 * help text of its own (KAN-984). */
export function catalogueModeOptions(t: (k: string) => string): { value: CatalogueBrowseMode; label: string }[] {
  return [
    { value: 'build', label: t('catalogueBrowse.mode.build') },
    { value: 'record', label: t('catalogueBrowse.mode.record') },
  ]
}

/** Facet field (camelCase, as the API returns it) → the canonical
 * reference list its value codes come from, so the grid can show
 * translated labels instead of raw codes. Only fields the stored brand tree
 * carries (KAN-892 — no size class, no euro norm): the vehicle kind is the
 * drill-down's scope, not a filter; `engineCycle` is not a filter field. */
export const FACET_LIST_CODE: Record<string, string> = {
  fuelType: 'fuel_type',
  bodyStyle: 'body_style',
  drivetrain: 'drivetrain',
  transmission: 'transmission',
}

/** The reference lists the grid shows labels from: the facet lists and the
 * vehicle kind (the drill-down's first choice). */
export const CATALOGUE_LABEL_LISTS: string[] = Array.from(new Set([...Object.values(FACET_LIST_CODE), 'vehicle_kind']))

/** KAN-981: `year` keeps a version produced in some year of the bounds, over its production
 * range — not a column, so it stays the endpoint's `yearMin`/`yearMax`. */
const YEAR_FIELD = 'year'

/** A coded field offers one value («ist»; there is no «ist nicht»), sent as the registry's
 * `equals` on its canonical code (KAN-461 PR-4d). A number offers «gleich», «mindestens»,
 * «höchstens» and «zwischen», inclusive, and «Nur leere» where served (Anto «A», KAN-1204) —
 * not the schema's «grösser/kleiner als»: a view
 * saved before KAN-458 says those and meant the inclusive bounds (ADR-102, one filter per
 * field, ranges included). */
const CODED_CONDITIONS = ['is']
const NUMERIC_CONDITIONS = ['equals', 'atLeast', 'atMost', 'between']

/** The served number conditions the catalogue does not offer: «grösser/kleiner als» (see above). */
export const CATALOGUE_UNOFFERED_NUMBER_CONDITIONS = ['greaterThan', 'lessThan']

/** The production years are years: «2019», never «2'019» (KAN-981, `ui-grid-filters.md`). */
const YEAR_COLUMNS = new Set(['productionFrom', 'productionTo'])

/** The served schema's filter fields the catalogue offers as they are: every field with a
 * condition, but the coded ones (offered from the facets, below) — the trim and CO₂ offer
 * none (KAN-892). */
function servedFields(t: (k: string) => string, schema: GridSchemaRead | undefined): FilterFieldDef[] {
  if (!schema) return []
  return filterFieldsFromGridSchema(schema, t)
    .filter((f) => !(f.id in FACET_LIST_CODE) && (f.conditions?.length ?? 0) > 0)
    .map((f) => {
      if (f.type !== 'number') return f
      const numberFormat = f.numberFormat ?? (YEAR_COLUMNS.has(f.id) ? 'ungrouped' : 'grouped')
      return { ...f, conditions: (f.conditions ?? []).filter((c) => !CATALOGUE_UNOFFERED_NUMBER_CONDITIONS.includes(c)), numberFormat }
    })
}

function yearField(t: (k: string) => string): FilterFieldDef {
  // A year is written as a year, «2020», never «2'020» (KAN-981).
  return { id: YEAR_FIELD, label: t('catalogueBrowse.filters.year'), type: 'number', numberFormat: 'ungrouped', conditions: NUMERIC_CONDITIONS }
}

/** Every field the catalogue grid can filter on, whatever the current facets hold — what a
 * predicate from the URL or a saved view is checked against (`offeredPredicates`), so one is
 * not dropped while the facets are still loading. Empty of the served fields until the schema
 * has arrived (the page waits for it). Labels are not shown from here. */
export function catalogueFilterScope(schema: GridSchemaRead | undefined): FilterFieldDef[] {
  const id = (k: string) => k
  return [
    ...Object.keys(FACET_LIST_CODE).map((field): FilterFieldDef => ({ id: field, label: field, type: 'select', conditions: CODED_CONDITIONS })),
    ...servedFields(id, schema),
    yearField(id),
  ]
}

/**
 * The grid's filter field list. A coded field offers the values the brand's stored tree holds
 * in view (`/catalogue/facets`, read from the shared cache — KAN-892), so a user never picks an
 * option that returns nothing (PRD FR-C-01); before a brand is chosen, or while the facets
 * load, no coded field is offered. Every other column is the served schema's
 * (`GET /v1/catalogue/variants/grid-schema`, KAN-461 PR-4d), and the production year is
 * offered always.
 */
export function buildCatalogueFilterFields(
  t: (k: string) => string,
  schema: GridSchemaRead | undefined,
  facets: CatalogueFacetsRead | undefined,
  labelFor: (listCode: string, valueCode: string) => string,
): FilterFieldDef[] {
  const fields: FilterFieldDef[] = []

  for (const [field, listCode] of Object.entries(FACET_LIST_CODE)) {
    const values = facets?.coded?.[field] ?? []
    if (values.length === 0) continue
    fields.push({
      id: field,
      label: t(`catalogueBrowse.filters.${field}`),
      type: 'select',
      options: values.map((v) => ({ value: v.valueCode, label: labelFor(listCode, v.valueCode) })),
      conditions: CODED_CONDITIONS,
    })
  }
  return [...fields, ...servedFields(t, schema), yearField(t)]
}

/**
 * FilterPredicate[] → catalogue `/variants` query params: one `filter` per predicate over the
 * column registry (`field:condition[:value]`, the list-query layer, ADR-179) — a coded value as
 * `equals` on its canonical code — and the production year as the inclusive `yearMin` /
 * `yearMax`. Every field and condition `buildCatalogueFilterFields` offers is sent;
 * `architecture/grid-filters-are-applied.test.ts` fails if one is not (KAN-458).
 */
export function applyCatalogueFilters(params: URLSearchParams, predicates: FilterPredicate[], fields: FilterFieldDef[]): void {
  for (const p of predicates) {
    if (p.fieldId in FACET_LIST_CODE) {
      if (p.condition === 'is' && typeof p.value === 'string' && p.value) params.append('filter', `${p.fieldId}:equals:${p.value}`)
    } else if (p.fieldId === YEAR_FIELD) {
      applyYear(params, p)
    } else {
      const filter = listQueryFilter(p, fields)
      if (filter !== null) params.append('filter', filter)
    }
  }
}

function applyYear(params: URLSearchParams, p: FilterPredicate): void {
  if (typeof p.value !== 'number') return
  const upper = p.condition === 'between' ? p.valueTo : p.value
  if (p.condition === 'atLeast' || p.condition === 'equals' || p.condition === 'between') {
    params.set('yearMin', bound(p.value, 'lower'))
  }
  if ((p.condition === 'atMost' || p.condition === 'equals' || p.condition === 'between') && typeof upper === 'number') {
    params.set('yearMax', bound(upper, 'upper'))
  }
}

/** A year is a whole number to the API (KAN-981); a typed fraction keeps
 * its meaning as an inclusive bound — «at least 2019.5» is from 2020, «at
 * most 2019.5» up to 2019, so «equals 2019.5» keeps nothing. */
function bound(value: number, side: 'lower' | 'upper'): string {
  return String(side === 'lower' ? Math.ceil(value) : Math.floor(value))
}

/** A catalogue number predicate saved before KAN-458 says «grösser als» /
 * «kleiner als», which the grid always sent as the inclusive `…Min` /
 * `…Max`. Read as «mindestens» / «höchstens» it keeps the effect it had and
 * now says so; every other predicate is returned as it was. */
export function readLegacyCataloguePredicates(predicates: FilterPredicate[]): FilterPredicate[] {
  return predicates.map((p) => {
    if (p.type !== 'number') return p
    if (p.condition === 'greaterThan') return { ...p, condition: 'atLeast' }
    if (p.condition === 'lessThan') return { ...p, condition: 'atMost' }
    return p
  })
}
