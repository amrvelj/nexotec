import {
  ALL_CONDITIONS_BY_TYPE,
  type FilterFieldDef,
  type FilterFieldType,
  type FilterPredicate,
} from '@nexotec/ui-kit'
import type { GridField, GridSchemaRead } from '../../api/types'

// KAN-461 — a grid on the shared list-query layer (app/core/list_query.py)
// derives its filter fields and sortable headers from the endpoint's served
// schema (`GET …/grid-schema`), the one source of truth (ADR-058, FR-UI-01):
// nothing here lists a field by hand.

type Translate = (key: string) => string

const KIT_TYPE: Record<GridField['type'], FilterFieldType> = {
  text: 'text',
  enum: 'select',
  number: 'number',
  money: 'number',
  date: 'date',
  datetime: 'date',
  boolean: 'boolean',
}

/** One filter field per served field, offering exactly the conditions the
 * endpoint applies (KAN-1204: a set, a day's bounds and «Nur leere» too — the
 * one filter editor's; the older builder leaves those out). A field named in
 * `ownOptions` takes the grid's own option list, and its served option keys are
 * never looked up: a lookup that finds no text is reported as a missing
 * translation even when the label is thrown away (KAN-1181 — the contacts'
 * cantons and languages, 30 keys a session reported on every visit). A field
 * withheld from this user (KAN-872) is none: neither its column is there. */
export function filterFieldsFromGridSchema(
  schema: GridSchemaRead,
  t: Translate,
  ownOptions: Readonly<Record<string, FilterFieldDef['options']>> = {},
): FilterFieldDef[] {
  return schema.fields.filter((field) => !field.withheld).map((field) => {
    const type = KIT_TYPE[field.type]
    const kitConditions = new Set<string>(ALL_CONDITIONS_BY_TYPE[type])
    const own = Object.hasOwn(ownOptions, field.field) ? ownOptions[field.field] : undefined
    return {
      id: field.field,
      label: t(field.labelKey),
      type,
      options: own ?? field.options?.map((o) => ({ value: o.value, label: t(o.labelKey) })),
      conditions: field.operators.filter((op) => kitConditions.has(op)),
      numberFormat: field.type === 'money' ? 'chf' : undefined,
    }
  })
}

/** KAN-872 (ADR-370) — the grid's columns without those whose figure the endpoint withholds from
 * this user («ohne Preise»): the served schema names them, no screen keeps a list of price
 * columns. A saved layout or view naming one keeps it; the grid shows it again once it is served.
 * `untilServed`: the default columns (KAN-946) this session is known not to read, left out while the
 * schema has not answered, so that their heading does not stand there empty for a moment. */
export function shownColumns<C extends { id?: string }>(
  columns: C[],
  schema: GridSchemaRead | undefined,
  untilServed: readonly string[] = [],
): C[] {
  const withheld = schema ? withheldFieldsOf(schema) : new Set(untilServed)
  return withheld.size === 0 ? columns : columns.filter((column) => column.id === undefined || !withheld.has(column.id))
}

/** The fields whose figure the endpoint withholds from this user. */
export function withheldFieldsOf(schema: GridSchemaRead | undefined): ReadonlySet<string> {
  return new Set((schema?.fields ?? []).filter((f) => f.withheld).map((f) => f.field))
}

/** The fields the endpoint sorts — `DataGrid`'s `sortableFields`. */
export function sortableFieldsOf(schema: GridSchemaRead | undefined): ReadonlySet<string> {
  return new Set((schema?.fields ?? []).filter((f) => f.sortable).map((f) => f.field))
}

function isDay(value: unknown): value is string {
  return typeof value === 'string' && value !== ''
}

function numberText(value: unknown, money: boolean): string {
  return typeof value === 'number' && Number.isFinite(value) ? (money ? value.toFixed(2) : String(value)) : ''
}

/** A predicate as the layer's `filter` parameter: `field:operator[:value]`
 * (money with two decimals, a range `low,high`, a day YYYY-MM-DD, a day
 * count, a boolean `true`/`false`; KAN-1204: a select's set as codes joined by
 * commas, a text's as a JSON array — a value may hold a comma —, «Nur leere»
 * without a value). Null for a predicate without the value its condition
 * needs — `offeredPredicates` passes none such. */
export function listQueryFilter(predicate: FilterPredicate, fields: FilterFieldDef[]): string | null {
  const field = fields.find((f) => f.id === predicate.fieldId)
  if (!field) return null
  const head = `${predicate.fieldId}:${predicate.condition}`
  const money = field.numberFormat === 'chf'
  if (predicate.condition === 'isEmpty') return head
  if (predicate.condition === 'in') {
    const values = predicate.values ?? []
    if (values.length === 0) return null
    // A set of only «(leer)» is «Nur leere» (ADR-397): an enum's empty list would read as no value.
    if (values.length === 1 && values[0] === '') return `${predicate.fieldId}:isEmpty`
    return `${head}:${predicate.type === 'select' ? values.join(',') : JSON.stringify(values)}`
  }
  switch (predicate.type) {
    case 'boolean':
      return `${head}:${predicate.value === false ? 'false' : 'true'}`
    case 'number': {
      const value =
        predicate.condition === 'between'
          ? `${numberText(predicate.value, money)},${numberText(predicate.valueTo, money)}`
          : numberText(predicate.value, money)
      return value && !value.startsWith(',') && !value.endsWith(',') ? `${head}:${value}` : null
    }
    case 'date':
      if (predicate.condition === 'inTheLastDays' || predicate.condition === 'moreThanDaysAgo') {
        return typeof predicate.days === 'number' ? `${head}:${predicate.days}` : null
      }
      if (predicate.condition === 'between') {
        return isDay(predicate.value) && isDay(predicate.valueTo) ? `${head}:${predicate.value},${predicate.valueTo}` : null
      }
      if (['on', 'before', 'after', 'atLeast', 'atMost'].includes(predicate.condition)) {
        return isDay(predicate.value) ? `${head}:${predicate.value}` : null
      }
      return head
    default:
      return typeof predicate.value === 'string' && predicate.value !== '' ? `${head}:${predicate.value}` : null
  }
}
