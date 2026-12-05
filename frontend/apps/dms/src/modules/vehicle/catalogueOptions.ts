import type { FilterFieldDef, FilterPredicate } from '@nexotec/ui-kit'
import type { CatalogueBrowseMode, CatalogueFacetsRead } from '../../api/types'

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

/** The numbers the stored brand tree filters on (KAN-892 — it carries no CO₂;
 * `ps` and the list price were never filters). `year` (KAN-981) keeps a
 * version produced in some year of the bounds, over its production range. */
const NUMERIC_FACET_FIELDS = ['kw', 'displacementCcm', 'doors', 'seats', 'year'] as const

/** The conditions `/catalogue/variants` honours exactly (KAN-458): one
 * coded value per field («ist»; there is no «ist nicht»), and the
 * inclusive `…Min`/`…Max` bounds read as «at least» / «at most»; «equals»
 * is both bounds at once, «zwischen» one bound each (ADR-102: a field holds
 * one filter, ranges included — KAN-981, «2016–2018» as one year filter). */
const CODED_CONDITIONS = ['is']
const NUMERIC_CONDITIONS = ['equals', 'atLeast', 'atMost', 'between']

/** Every field the catalogue grid can filter on, whatever the current
 * facets hold — what a predicate from the URL or a saved view is checked
 * against (`offeredPredicates`), so one is not dropped while the facets
 * are still loading. Labels are not shown from here. */
export const CATALOGUE_FILTER_SCOPE: FilterFieldDef[] = [
  ...Object.keys(FACET_LIST_CODE).map((id): FilterFieldDef => ({ id, label: id, type: 'select', conditions: CODED_CONDITIONS })),
  ...NUMERIC_FACET_FIELDS.map((id): FilterFieldDef => ({ id, label: id, type: 'number', conditions: NUMERIC_CONDITIONS })),
]

/**
 * The FilterBuilder field list. A coded field offers the values the brand's
 * stored tree holds in view (`/catalogue/facets`, read from the shared cache —
 * KAN-892), so a user never picks an option that returns nothing (PRD
 * FR-C-01); before a brand is chosen, or while the facets load, no coded
 * field is offered. The numbers are typed freely — the facets carry no
 * min/max — and are offered always.
 */
export function buildCatalogueFilterFields(
  t: (k: string) => string,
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

  for (const field of NUMERIC_FACET_FIELDS) {
    fields.push({
      id: field,
      label: t(`catalogueBrowse.filters.${field}`),
      type: 'number',
      // KAN-421: a saved filter reads its value as the grid shows it — every
      // figure here through the Swiss formatter (no CHF: the price is no
      // filter); a year is written as a year, «2020», never «2'020» (KAN-981).
      numberFormat: field === 'year' ? 'ungrouped' : 'grouped',
      conditions: NUMERIC_CONDITIONS,
    })
  }

  return fields
}

/**
 * FilterPredicate[] → catalogue `/variants` query params. `/catalogue`
 * accepts one equality per coded field and `<field>Min` / `<field>Max` per
 * numeric field, both inclusive. Every field and condition
 * `buildCatalogueFilterFields` offers is sent;
 * `architecture/grid-filters-are-applied.test.ts` fails if one is not
 * (KAN-458).
 */
export function applyCatalogueFilters(params: URLSearchParams, predicates: FilterPredicate[]): void {
  for (const p of predicates) {
    if (p.fieldId in FACET_LIST_CODE) {
      if (p.condition === 'is' && typeof p.value === 'string') params.set(p.fieldId, p.value)
    } else if ((NUMERIC_FACET_FIELDS as readonly string[]).includes(p.fieldId) && typeof p.value === 'number') {
      const lower = p.value
      const upper = p.condition === 'between' ? p.valueTo : p.value
      if (p.condition === 'atLeast' || p.condition === 'equals' || p.condition === 'between') {
        params.set(`${p.fieldId}Min`, bound(p.fieldId, lower, 'lower'))
      }
      if ((p.condition === 'atMost' || p.condition === 'equals' || p.condition === 'between') && typeof upper === 'number') {
        params.set(`${p.fieldId}Max`, bound(p.fieldId, upper, 'upper'))
      }
    }
  }
}

/** A year is a whole number to the API (KAN-981); a typed fraction keeps
 * its meaning as an inclusive bound — «at least 2019.5» is from 2020, «at
 * most 2019.5» up to 2019, so «equals 2019.5» keeps nothing. Every other
 * number is sent as typed. */
function bound(fieldId: string, value: number, side: 'lower' | 'upper'): string {
  if (fieldId !== 'year') return String(value)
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
