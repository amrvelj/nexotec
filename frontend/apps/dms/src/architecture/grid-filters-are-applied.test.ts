/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'
import {
  conditionsForField,
  editorConditionsForField,
  type FilterFieldDef,
  type FilterPredicate,
} from '@nexotec/ui-kit'
import { applyGroupStockFilters, applyStockFilters, buildGroupStockFilterFields, buildStockFilterFields } from '../modules/stock/stockOptions'
import {
  applyContactFilters,
  buildContactDealFilterFields,
  buildContactExternalIdFilterFields,
  buildContactHistoryFilterFields,
  buildContactFilterFields,
  buildContactVehicleFilterFields,
  filterContactDeals,
  filterContactExternalIds,
  filterContactHistory,
  filterContactVehicles,
} from '../modules/contact/contactOptions'
import type { ContactDealRow } from '../modules/contact/components/contact-detail/OffersContractsTab'
import { applyServiceOrderFilters, buildServiceOrderFilterFields } from '../modules/aftersales/serviceOrderOptions'
import { applyValuationFilters, buildValuationFilterFields } from '../modules/valuation/valuationOptions'
import { applySalesDealFilters, buildSalesDealFilterFields } from '../modules/sales/salesOptions'
import { applyUserFilters, buildUserFilterFields } from '../modules/admin/userOptions'
import { applySupportSessionFilters, buildSupportSessionFilterFields } from '../modules/admin/components/supportSessions/supportSessionOptions'
import {
  applyArticleFilters,
  buildArticleFilterFields,
  buildSupplierFilterFields,
  buildWithoutOrderFilterFields,
  filterPartsWithoutOrder,
  filterSuppliers,
} from '../modules/parts/partsOptions'
import type { AuditEventRead, ContactExternalIdRead, ContactVehicleRead, PartsSupplierRead, PartWithoutOrderRead } from '../api/types'
import {
  applyCatalogueFilters,
  buildCatalogueFilterFields,
  CATALOGUE_UNOFFERED_NUMBER_CONDITIONS,
  catalogueFilterScope,
  FACET_LIST_CODE,
} from '../modules/vehicle/catalogueOptions'
import { applyVehicleFilters, buildVehicleFilterFields } from '../modules/vehicle/vehicleListOptions'
import type { CatalogueFacetsRead, GridSchemaRead } from '../api/types'
import gridSchemas from '../api/gridSchemas.json'
import { buildLocationFilterFields, filterLocations } from '../modules/admin/components/locations/locationOptions'
import { location } from '../test/fixtures'
import { buildReferenceFilterFields, filterReferenceValues } from '../modules/admin/referenceData'
import { buildStandardTextFilterFields, filterStandardTexts } from '../modules/admin/components/standardTexts/standardTextFilters'
import type { TextEntry } from '../modules/admin/components/standardTexts/standardTextModel'
import { buildUiStringFilterFields, filterUiStrings } from '../modules/admin/components/translations/uiStringFilters'
import { buildStandardTextSeedFilterFields, filterStandardTextSeeds } from '../modules/admin/components/translations/standardTextSeedFilters'
import { buildMissingTranslationFilterFields, filterMissingTranslations } from '../modules/admin/components/translations/missingTranslationFilters'
import { buildBrandFilterFields, filterBrands } from '../modules/vehicle/components/catalogue/brandFilters'
import { buildMappingGapFilterFields, filterMappingGaps } from '../modules/vehicle/components/mappingGapFilters'
import { buildExportFilterFields, filterExports } from '../modules/admin/components/dataExport/exportFilters'
import { buildDealershipFilterFields, filterDealerships } from '../modules/admin/components/dealerships/dealershipFilters'
import { buildRecoveryFilterFields, filterRecoveryUsers } from '../modules/admin/components/recovery/recoveryFilters'
import { buildStaffFilterFields, filterStaff } from '../modules/admin/components/supportSessions/staffFilters'
import { buildWagenbuchFilterFields, filterWagenbuch } from '../modules/stock/components/stock-detail/wagenbuchFilters'
import type { BrandRead, DealershipRead, ExportRead, MappingGapRead, LedgerEntryRead, PlatformStaffEntry, RecoveryUserRead } from '../api/types'
import type { MissingTranslationRead } from '../api/types'
import type { StandardTextSeedGroup } from '../api/types'
import type { UiTranslationKeyRead } from '../api/types'
import type { ReferenceValueRead } from '../api/types'
import type { LocationRead } from '../api/types'

// KAN-458: the Stock grid offered «Zustand = Neu», showed it as an active
// filter, and never sent it — the list still held used cars. A grid may
// offer only a predicate its list endpoint applies (UI/UX spec U-09). Two
// checks:
//
// 1. Behaviour: for every grid, every offered field × condition is run
//    through the grid's own predicate-to-params mapper with a sample value,
//    and must set a query parameter that its list endpoint declares (read
//    from the generated `schema.d.ts` — FastAPI ignores an unknown one, which
//    is how the original defect would hide one layer down). The mapper is
//    executed, not read, so a comment cannot satisfy it. Since KAN-461 PR-2
//    no grid declares a filter on a column (`meta.filter`, read from each
//    page with the TypeScript compiler): its fields come from a served
//    schema or its options module.
// 2. Shape: no mapper contains a `continue` — the statement the original
//    mappers dropped an offered predicate with.
// 3. Coverage: every file that renders a filter control (`GridFilterPanel`,
//    or `DataGrid`'s `headingFilters`) with anything but an empty field list
//    must be one of the grids check 1 runs, and must call its mapper and
//    `offeredPredicates` (so a predicate from the URL or a saved view that
//    the grid cannot send is neither sent nor shown). A new filterable grid
//    fails here until it is added.
// 4. Browser filters (KAN-1070, ADR-338): a short list read whole filters
//    where it sorts, in the browser; a date only by «ab» / «bis» a day
//    (KAN-1106). Its filter function is run the same
//    way: every offered field × condition must narrow a sample of rows to a
//    non-empty part of them — a condition it ignores keeps them all, one it
//    cannot apply throws.

const SRC_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')
const SKIP_DIR_NAMES = new Set(['node_modules', 'dist', 'build', '.git'])

type Mapper = (params: URLSearchParams, predicates: FilterPredicate[]) => void

/** Grid file (relative to src) → the mapper it must call. */
const COVERED_GRIDS: Record<string, string> = {
  'modules/stock/pages/StockListPage.tsx': 'applyStockFilters',
  'modules/stock/components/GroupStockGrid.tsx': 'applyGroupStockFilters',
  'modules/contact/pages/ContactsListPage.tsx': 'applyContactFilters',
  'modules/vehicle/pages/VehiclesListPage.tsx': 'applyVehicleFilters',
  'modules/vehicle/components/catalogue/CatalogueBrowseGrid.tsx': 'applyCatalogueFilters',
  'modules/aftersales/pages/ServiceOrdersListPage.tsx': 'applyServiceOrderFilters',
  'modules/valuation/pages/ValuationsListPage.tsx': 'applyValuationFilters',
  'modules/sales/pages/SalesListPage.tsx': 'applySalesDealFilters',
  'modules/parts/pages/ArticlesListPage.tsx': 'applyArticleFilters',
  'modules/parts/components/SupplierArticlesGrid.tsx': 'applyArticleFilters',
  'modules/parts/pages/SuppliersListPage.tsx': 'filterSuppliers',
  'modules/parts/pages/WithoutOrderListPage.tsx': 'filterPartsWithoutOrder',
  'modules/admin/pages/UsersListPage.tsx': 'applyUserFilters',
  'modules/admin/components/supportSessions/ServedLogGrid.tsx': 'applySupportSessionFilters',
  'modules/contact/components/contact-detail/VehiclesTab.tsx': 'filterContactVehicles',
  'modules/contact/components/contact-detail/OffersContractsTab.tsx': 'filterContactDeals',
  'modules/contact/components/contact-detail/ExternalIdsTab.tsx': 'filterContactExternalIds',
  'modules/contact/components/contact-detail/HistoryTab.tsx': 'filterContactHistory',
  'modules/admin/pages/LocationsListPage.tsx': 'filterLocations',
  'modules/admin/pages/ReferenceDataPage.tsx': 'filterReferenceValues',
  'modules/admin/pages/StandardTextsPage.tsx': 'filterStandardTexts',
  'modules/admin/components/translations/UiStringsPanel.tsx': 'filterUiStrings',
  'modules/admin/components/translations/StandardTextSeedsPanel.tsx': 'filterStandardTextSeeds',
  'modules/admin/components/translations/MissingTranslationsCard.tsx': 'filterMissingTranslations',
  'modules/vehicle/components/catalogue/BrandsAdmin.tsx': 'filterBrands',
  'modules/admin/pages/AccountRecoveryPage.tsx': 'filterRecoveryUsers',
  'modules/admin/pages/PlatformUsersPage.tsx': 'filterStaff',
  'modules/stock/components/stock-detail/WagenbuchTab.tsx': 'filterWagenbuch',
  'modules/vehicle/components/MappingGapsQueue.tsx': 'filterMappingGaps',
  'modules/admin/components/dataExport/ExportsGrid.tsx': 'filterExports',
  'modules/admin/pages/AllDealershipsPage.tsx': 'filterDealerships',
}

/** Mapper → the module that defines it and the list endpoint it feeds. */
const MAPPERS: Record<string, { module: string; endpoint: string }> = {
  applyStockFilters: { module: 'modules/stock/stockOptions.ts', endpoint: '/v1/inventory/stock-items' },
  applyGroupStockFilters: { module: 'modules/stock/stockOptions.ts', endpoint: '/v1/inventory/groups/mine/stock-items' },
  applyContactFilters: { module: 'modules/contact/contactOptions.ts', endpoint: '/v1/contacts' },
  applyVehicleFilters: { module: 'modules/vehicle/vehicleListOptions.ts', endpoint: '/v1/vehicle-mdm/search' },
  applyCatalogueFilters: { module: 'modules/vehicle/catalogueOptions.ts', endpoint: '/v1/catalogue/variants' },
  applyServiceOrderFilters: { module: 'modules/aftersales/serviceOrderOptions.ts', endpoint: '/v1/service-orders' },
  applyValuationFilters: { module: 'modules/valuation/valuationOptions.ts', endpoint: '/v1/valuations' },
  applySalesDealFilters: { module: 'modules/sales/salesOptions.ts', endpoint: '/v1/sales/deals' },
  applyArticleFilters: { module: 'modules/parts/partsOptions.ts', endpoint: '/v1/dealerships/{dealership_id}/parts/articles' },
  applyUserFilters: { module: 'modules/admin/userOptions.ts', endpoint: '/v1/dealerships/{dealership_id}/users' },
  // KAN-1231, KAN-914: one mapper feeds the logs (`ServedLogGrid`); the Betrieb's endpoint here, the others in their behaviour cases.
  applySupportSessionFilters: { module: 'modules/admin/components/supportSessions/supportSessionOptions.ts', endpoint: '/v1/dealerships/{dealership_id}/support-sessions' },
}

/** Browser filter → the module that defines it (no endpoint: the rows are filtered where they are sorted). */
const BROWSER_FILTERS: Record<string, { module: string }> = {
  filterSuppliers: { module: 'modules/parts/partsOptions.ts' },
  filterPartsWithoutOrder: { module: 'modules/parts/partsOptions.ts' },
  filterContactVehicles: { module: 'modules/contact/contactOptions.ts' },
  filterContactDeals: { module: 'modules/contact/contactOptions.ts' },
  filterContactExternalIds: { module: 'modules/contact/contactOptions.ts' },
  filterContactHistory: { module: 'modules/contact/contactOptions.ts' },
  filterLocations: { module: 'modules/admin/components/locations/locationOptions.ts' },
  filterReferenceValues: { module: 'modules/admin/referenceData.ts' },
  filterStandardTexts: { module: 'modules/admin/components/standardTexts/standardTextFilters.ts' },
  filterUiStrings: { module: 'modules/admin/components/translations/uiStringFilters.ts' },
  filterStandardTextSeeds: { module: 'modules/admin/components/translations/standardTextSeedFilters.ts' },
  filterMissingTranslations: { module: 'modules/admin/components/translations/missingTranslationFilters.ts' },
  filterBrands: { module: 'modules/vehicle/components/catalogue/brandFilters.ts' },
  filterMappingGaps: { module: 'modules/vehicle/components/mappingGapFilters.ts' },
  filterExports: { module: 'modules/admin/components/dataExport/exportFilters.ts' },
  filterDealerships: { module: 'modules/admin/components/dealerships/dealershipFilters.ts' },
  filterRecoveryUsers: { module: 'modules/admin/components/recovery/recoveryFilters.ts' },
  filterStaff: { module: 'modules/admin/components/supportSessions/staffFilters.ts' },
  filterWagenbuch: { module: 'modules/stock/components/stock-detail/wagenbuchFilters.ts' },
}

/** Every offered `field:condition` a browser filter does not apply: it must keep a non-empty part
 * of three rows (the sample value, another value, none) and drop at least one. */
function unappliedInBrowser<T>(fields: FilterFieldDef[], filter: (rows: T[], predicates: FilterPredicate[]) => T[], rowWith: (fieldId: string, value: unknown) => T): string[] {
  const missing: string[] = []
  for (const field of fields) {
    for (const condition of conditionsForField(field)) {
      const predicate = samplePredicate(field, condition)
      const sample = predicate.value
      // A date bound (KAN-1106) drops a day on its far side: before «ab», after «bis».
      const other =
        typeof sample === 'number'
          ? condition === 'atMost' || condition === 'lessThan' ? 1 : 100
          : field.type === 'date' ? (condition === 'onOrBefore' ? '2026-03-13' : '2026-03-11') : 'other'
      const rows = [rowWith(field.id, sample), rowWith(field.id, other), rowWith(field.id, null)]
      let kept: T[]
      try {
        kept = filter(rows, [predicate])
      } catch {
        missing.push(`${field.id}:${condition} throws`)
        continue
      }
      if (kept.length === 0 || kept.length === rows.length) missing.push(`${field.id}:${condition}`)
    }
  }
  return missing
}

const SCHEMA = readFileSync(join(SRC_ROOT, 'api/schema.d.ts'), 'utf8')

/** The query parameter names `schema.d.ts` declares for `GET <path>`. */
function queryParamsOf(path: string): Set<string> {
  const pathAt = SCHEMA.indexOf(`    "${path}": {`)
  const operation = /get: operations\["([^"]+)"\]/.exec(SCHEMA.slice(pathAt))?.[1]
  const opAt = SCHEMA.indexOf(`\n    ${operation}: {`)
  const queryAt = SCHEMA.indexOf('query?: {', opAt)
  const block = SCHEMA.slice(queryAt, SCHEMA.indexOf('\n            };', queryAt))
  return new Set([...block.matchAll(/^\s+"?([A-Za-z_][\w]*)"?\??:/gm)].map((m) => m[1]))
}

function samplePredicate(field: FilterFieldDef, condition: string): FilterPredicate {
  const base = { id: `${field.id}:${condition}`, fieldId: field.id, type: field.type, condition }
  // KAN-1204 (ADR-377 (3)): a set holds the values ticked; «Nur leere» carries none.
  if (condition === 'in') return { ...base, values: field.type === 'select' ? [field.options?.[0]?.value ?? 'sample'] : ['a', 'b, c'] }
  if (condition === 'isEmpty') return base
  if (field.type === 'date' && condition === 'between') return { ...base, value: '2026-03-01', valueTo: '2026-03-31' }
  switch (field.type) {
    case 'select':
      return { ...base, value: field.options?.[0]?.value ?? 'sample' }
    case 'number':
      return condition === 'between' ? { ...base, value: 5, valueTo: 9 } : { ...base, value: 5 }
    case 'date':
      return ['on', 'before', 'after', 'onOrAfter', 'onOrBefore', 'atLeast', 'atMost'].includes(condition) ? { ...base, value: '2026-03-12' } : { ...base, days: 7 }
    case 'boolean':
      return { ...base, value: true }
    case 'text':
      return { ...base, value: 'sample' }
  }
}

/**
 * The served conditions the one filter editor does not set, by type (KAN-1204, ADR-377 (2), Anto «A»):
 * the older ones a link or a saved view still carries — an exact text, a select's exclusion, a number's
 * strict bounds, a date's relative and single-day conditions. A grid narrowed to them shows them as
 * chips; the editor, opened on one, replaces or removes it (ADR-102). Named here, not worked out, so a newly served condition
 * the editor does not offer fails until it is ruled one of these.
 */
const SET_ONLY_BY_A_LINK_OR_VIEW: Record<FilterFieldDef['type'], readonly string[]> = {
  text: ['equals', 'notEquals'],
  select: ['isNot'],
  number: ['equals', 'greaterThan', 'lessThan'],
  date: ['today', 'thisWeek', 'thisMonth', 'thisYear', 'inTheLastDays', 'moreThanDaysAgo', 'on', 'before', 'after'],
  boolean: [],
}

/**
 * KAN-1204 (ADR-397): the conditions ADR-377 (3) adds (a set, a day's bounds, «Nur leere») are served
 * since UIR-01 PR 3e (a text's set aside, `NOT_YET_SERVED`: the editor offers it only with values to
 * tick). A field carries exactly what is served; the kit's one filter editor offers every one of them
 * (`editorConditionsForField`) but those only a link or a saved view sets, so no served condition is
 * one nothing explains. The older Filter Builder, which offered the rest, left the kit with KAN-1207.
 */
function expectOffered(field: FilterFieldDef, served: string[], label: string): void {
  expect([...conditionsForField(field)].sort(), label).toEqual([...served].sort())
  const editor = new Set<string>(editorConditionsForField(field))
  const unexplained = served.filter((op) => !editor.has(op) && !SET_ONLY_BY_A_LINK_OR_VIEW[field.type].includes(op))
  expect(unexplained, `${label} (filter editor)`).toEqual([])
}

/** Every offered `field:condition` the mapper sends nothing for, or sends
 * under a parameter the endpoint does not declare. */
function unmapped(fields: FilterFieldDef[], apply: Mapper, declared?: Set<string>): string[] {
  const missing: string[] = []
  for (const field of fields) {
    for (const condition of conditionsForField(field)) {
      const params = new URLSearchParams()
      apply(params, [samplePredicate(field, condition)])
      const sent = [...params.keys()]
      if (sent.length === 0) missing.push(`${field.id}:${condition}`)
      for (const name of sent) {
        if (declared && !declared.has(name)) missing.push(`${field.id}:${condition} sends undeclared ${name}`)
      }
    }
  }
  return missing
}

/** `continue` statements inside the named function of a module. */
function continuesIn(fileName: string, text: string, functionName: string): string[] {
  const file = parse(fileName, text)
  const found: string[] = []
  let seen = false
  walk(file, (node) => {
    if (!ts.isFunctionDeclaration(node) || node.name?.text !== functionName) return
    seen = true
    walk(node, (inner) => {
      if (ts.isContinueStatement(inner)) {
        const line = file.getLineAndCharacterOfPosition(inner.getStart()).line + 1
        found.push(`${fileName}:${line} — ${functionName} drops a predicate with continue`)
      }
    })
  })
  return seen ? found : [`${fileName} defines no ${functionName}`]
}

const t = (key: string) => key

function parse(fileName: string, text: string): ts.SourceFile {
  return ts.createSourceFile(fileName, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
}

function walk(node: ts.Node, visit: (n: ts.Node) => void): void {
  visit(node)
  node.forEachChild((child) => walk(child, visit))
}

function stringProperty(literal: ts.ObjectLiteralExpression, name: string): string | undefined {
  for (const p of literal.properties) {
    if (ts.isPropertyAssignment(p) && p.name.getText() === name && ts.isStringLiteralLike(p.initializer)) {
      return p.initializer.text
    }
  }
  return undefined
}

/** The columns' `meta: { filter: { type, param, conditions } }` literals of
 * a page, as FilterFieldDefs keyed by the column's own `id` — the id a
 * predicate stores (options are not needed to judge the mapping). A filter
 * that is not such a literal, or a column without a literal `id`, is
 * reported rather than skipped. */
function columnFilterFields(fileName: string, text: string): { fields: FilterFieldDef[]; problems: string[] } {
  const fields: FilterFieldDef[] = []
  const problems: string[] = []
  const file = parse(fileName, text)
  walk(file, (node) => {
    const isFilter = (ts.isPropertyAssignment(node) || ts.isShorthandPropertyAssignment(node)) && node.name.getText() === 'filter'
    if (!isFilter) return
    const meta = node.parent.parent
    if (!ts.isPropertyAssignment(meta) || meta.name.getText() !== 'meta') return
    const line = file.getLineAndCharacterOfPosition(node.getStart()).line + 1
    const column = meta.parent
    const id = ts.isObjectLiteralExpression(column) ? stringProperty(column, 'id') : undefined
    const literal = ts.isPropertyAssignment(node) ? node.initializer : undefined
    if (!literal || !ts.isObjectLiteralExpression(literal) || !id) {
      problems.push(`${fileName}:${line} — a column filter must be an object literal on a column with a literal id`)
      return
    }
    const type = stringProperty(literal, 'type') as FilterFieldDef['type'] | undefined
    const param = stringProperty(literal, 'param')
    const conditionsProp = literal.properties.find(
      (p): p is ts.PropertyAssignment => ts.isPropertyAssignment(p) && p.name.getText() === 'conditions',
    )
    const conditions =
      conditionsProp && ts.isArrayLiteralExpression(conditionsProp.initializer)
        ? conditionsProp.initializer.elements.map((e) => (ts.isStringLiteralLike(e) ? e.text : null))
        : null
    if (!type || !param || !conditions || conditions.includes(null)) {
      problems.push(`${fileName}:${line} — a column filter needs a literal type, param and conditions list`)
      return
    }
    fields.push({ id, label: id, type, param, conditions: conditions as string[] })
  })
  return { fields, problems }
}

function collectFiles(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    if (SKIP_DIR_NAMES.has(entry)) continue
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) collectFiles(full, out)
    else if (/\.tsx$/.test(entry) && !/\.test\.tsx$/.test(entry)) out.push(full)
  }
  return out
}

function calls(file: ts.SourceFile, name: string): boolean {
  let found = false
  walk(file, (node) => {
    if (ts.isCallExpression(node) && node.expression.getText() === name) found = true
  })
  return found
}

// The grid's filter surfaces (KAN-1204 PR 3e): «Filter»'s field list and the headings' filter signs
// (`DataGrid`'s `headingFilters`). The older controls they replaced left the kit with KAN-1207.
const FILTER_CONTROLS = new Set(['GridFilterPanel'])
const FILTER_CONTROL_PATTERN = /<GridFilterPanel\b|\bheadingFilters=/

/** Problems with one file's filter controls; `covered` names its mapper. */
function coverageProblems(fileName: string, text: string, covered: Record<string, string>): string[] {
  if (!FILTER_CONTROL_PATTERN.test(text)) return []
  const file = parse(fileName, text)
  let offersFields = false
  walk(file, (node) => {
    if (!(ts.isJsxSelfClosingElement(node) || ts.isJsxOpeningElement(node))) return
    const headings = node.attributes.properties.some((a) => ts.isJsxAttribute(a) && a.name.getText() === 'headingFilters')
    if (headings) offersFields = true
    if (!FILTER_CONTROLS.has(node.tagName.getText())) return
    for (const attr of node.attributes.properties) {
      // A spread may carry `fields`; it is judged as offering them.
      if (ts.isJsxSpreadAttribute(attr)) offersFields = true
      if (!ts.isJsxAttribute(attr) || attr.name.getText() !== 'fields') continue
      const expr = attr.initializer && ts.isJsxExpression(attr.initializer) ? attr.initializer.expression : undefined
      if (!(expr && ts.isArrayLiteralExpression(expr) && expr.elements.length === 0)) offersFields = true
    }
  })
  if (!offersFields) return []
  const mapper = covered[fileName]
  if (!mapper) return [`${fileName} offers filter fields but is not covered by grid-filters-are-applied.test.ts`]
  const out: string[] = []
  if (!calls(file, mapper)) out.push(`${fileName} does not call ${mapper}`)
  if (!calls(file, 'offeredPredicates')) out.push(`${fileName} does not narrow its predicates with offeredPredicates`)
  return out
}

describe('every offered filter is applied server-side (KAN-458)', () => {
  it('Stock: every field and condition of the served grid schema is offered and sent (KAN-461)', () => {
    const schema = (gridSchemas as Record<string, GridSchemaRead>)['/v1/inventory/stock-items']
    const fields = buildStockFilterFields(t, schema)
    expect(fields.map((f) => f.id)).toEqual(schema.fields.map((f) => f.field))
    // Every condition the endpoint serves is offered by the one filter editor, or set only by a link or a view.
    for (const field of schema.fields) {
      expectOffered(fields.find((f) => f.id === field.field)!, field.operators, field.field)
    }
    const apply: Mapper = (params, predicates) => applyStockFilters(params, predicates, fields)
    expect(unmapped(fields, apply, queryParamsOf(MAPPERS.applyStockFilters.endpoint))).toEqual([])
  })

  it('Stock: a predicate goes out as one filter parameter, field:condition:value (KAN-461)', () => {
    const schema = (gridSchemas as Record<string, GridSchemaRead>)['/v1/inventory/stock-items']
    const fields = buildStockFilterFields(t, schema)
    const params = new URLSearchParams()
    applyStockFilters(
      params,
      [
        { id: 'a', fieldId: 'listPrice', type: 'number', condition: 'between', value: 10000, valueTo: 25000.5 },
        { id: 'b', fieldId: 'condition', type: 'select', condition: 'isNot', value: 'used' },
        { id: 'c', fieldId: 'purchaseDate', type: 'date', condition: 'before', value: '2026-03-12' },
        { id: 'd', fieldId: 'updatedAt', type: 'date', condition: 'inTheLastDays', days: 30 },
        { id: 'e', fieldId: 'isInvoiceable', type: 'boolean', condition: 'is', value: false },
        { id: 'f', fieldId: 'supplierLabel', type: 'text', condition: 'contains', value: 'a:b' },
      ],
      fields,
    )
    expect(params.getAll('filter')).toEqual([
      'listPrice:between:10000.00,25000.50',
      'condition:isNot:used',
      'purchaseDate:before:2026-03-12',
      'updatedAt:inTheLastDays:30',
      'isInvoiceable:is:false',
      'supplierLabel:contains:a:b',
    ])
  })

  it('Stock: a set, a day\'s bounds and «Nur leere» go out as the layer reads them (KAN-1204)', () => {
    const schema = (gridSchemas as Record<string, GridSchemaRead>)['/v1/inventory/stock-items']
    const fields = buildStockFilterFields(t, schema)
    const params = new URLSearchParams()
    applyStockFilters(
      params,
      [
        { id: 'a', fieldId: 'condition', type: 'select', condition: 'in', values: ['new', 'used'] },
        { id: 'b', fieldId: 'locationLabel', type: 'text', condition: 'in', values: ['Zürich', 'Halle 2, Nord'] },
        { id: 'c', fieldId: 'purchaseDate', type: 'date', condition: 'between', value: '2026-03-01', valueTo: '2026-03-31' },
        { id: 'd', fieldId: 'orderDate', type: 'date', condition: 'atLeast', value: '2026-01-01' },
        { id: 'e', fieldId: 'expectedDelivery', type: 'date', condition: 'atMost', value: '2026-06-30' },
        { id: 'f', fieldId: 'odometerKm', type: 'number', condition: 'isEmpty' },
        // PR 3b (ADR-397): a set's «(leer)» is its empty member; «Nur leere» on a text and a yes/no too.
        { id: 'g', fieldId: 'supplierLabel', type: 'text', condition: 'in', values: ['', 'Garage Nord'] },
        { id: 'h', fieldId: 'pipelineRef', type: 'text', condition: 'isEmpty' },
        { id: 'i', fieldId: 'supplierIsVatRegistered', type: 'boolean', condition: 'isEmpty' },
        { id: 'j', fieldId: 'condition', type: 'select', condition: 'in', values: [''] },
      ],
      fields,
    )
    expect(params.getAll('filter')).toEqual([
      'condition:in:new,used',
      'locationLabel:in:["Zürich","Halle 2, Nord"]',
      'purchaseDate:between:2026-03-01,2026-03-31',
      'orderDate:atLeast:2026-01-01',
      'expectedDelivery:atMost:2026-06-30',
      'odometerKm:isEmpty',
      'supplierLabel:in:["","Garage Nord"]',
      'pipelineRef:isEmpty',
      'supplierIsVatRegistered:isEmpty',
      'condition:isEmpty', // a set of only «(leer)» goes out as «Nur leere» (an enum's empty list is no value)
    ])
  })

  it('Group stock: the Betrieb filter, «ist» and «ist nicht», is sent (KAN-565)', () => {
    const fields = buildGroupStockFilterFields(t, [{ id: 'd-1', label: 'Garage Nord AG' }])
    expect(fields.map((f) => f.id)).toEqual(['dealershipId'])
    expect(
      unmapped(fields, applyGroupStockFilters, queryParamsOf(MAPPERS.applyGroupStockFilters.endpoint)),
    ).toEqual([])
  })

  it('Contacts: every field and condition of the served grid schema is offered and sent (KAN-461 PR-2)', () => {
    const schema = (gridSchemas as Record<string, GridSchemaRead>)['/v1/contacts']
    const fields = buildContactFilterFields(t, schema, [{ value: 'user-1', label: 'Zora' }], [{ value: 'privat', label: 'Privat' }])
    // The advisor and contact groups take no `filter` condition: they are the
    // grid's own selects, sent through their own parameters.
    const ownSelects = ['advisor', 'contactGroups']
    expect(fields.map((f) => f.id)).toEqual(
      schema.fields.filter((f) => f.operators.length > 0 || ownSelects.includes(f.field)).map((f) => f.field),
    )
    for (const field of schema.fields.filter((f) => f.operators.length > 0)) {
      expectOffered(fields.find((f) => f.id === field.field)!, field.operators, field.field)
    }
    const apply: Mapper = (params, predicates) => applyContactFilters(params, predicates, fields)
    expect(unmapped(fields, apply, queryParamsOf(MAPPERS.applyContactFilters.endpoint))).toEqual([])
    // «Nicht zugewiesen» and its exclusion are sent too (KAN-200, KAN-476).
    const advisor = fields.find((f) => f.id === 'advisor')!
    for (const condition of ['is', 'isNot']) {
      const params = new URLSearchParams()
      applyContactFilters(params, [{ id: 'u', fieldId: 'advisor', type: 'select', condition, value: advisor.options![0].value }], fields)
      expect([...params.keys()], condition).toEqual([condition === 'is' ? 'unassigned' : 'assigned'])
    }
  })

  it('Vehicles: every field and condition of the served grid schema is offered and sent (KAN-461 PR-3)', () => {
    const schema = (gridSchemas as Record<string, GridSchemaRead>)['/v1/vehicle-mdm/search']
    const fields = buildVehicleFilterFields(t, schema)
    expect(fields.map((f) => f.id)).toEqual(schema.fields.map((f) => f.field))
    // KAN-1168 (Anto, 2026-12-15): the Kontrollschild is a filter like the others.
    expect(fields.map((f) => f.id)).toContain('plate')
    // Every condition the endpoint serves is offered by the one filter editor, or set only by a link or a view.
    for (const field of schema.fields) {
      expectOffered(fields.find((f) => f.id === field.field)!, field.operators, field.field)
    }
    const apply: Mapper = (params, predicates) => applyVehicleFilters(params, predicates, fields)
    expect(unmapped(fields, apply, queryParamsOf(MAPPERS.applyVehicleFilters.endpoint))).toEqual([])
    const params = new URLSearchParams()
    applyVehicleFilters(
      params,
      [
        { id: 'a', fieldId: 'make', type: 'text', condition: 'contains', value: 'Alfa' },
        { id: 'b', fieldId: 'mileage', type: 'number', condition: 'between', value: 10000, valueTo: 50000 },
        { id: 'c', fieldId: 'identifierKind', type: 'select', condition: 'isNot', value: 'chassis_number' },
        { id: 'd', fieldId: 'firstRegistrationDate', type: 'date', condition: 'before', value: '1981-01-01' },
        { id: 'e', fieldId: 'updatedAt', type: 'date', condition: 'inTheLastDays', days: 30 },
      ],
      fields,
    )
    expect(params.getAll('filter')).toEqual([
      'make:contains:Alfa',
      'mileage:between:10000,50000',
      'identifierKind:isNot:chassis_number',
      'firstRegistrationDate:before:1981-01-01',
      'updatedAt:inTheLastDays:30',
    ])
  })

  it('no grid declares a filter on a column by hand (KAN-461 PR-2)', () => {
    for (const file of Object.keys(COVERED_GRIDS)) {
      const { fields, problems } = columnFilterFields(file, readFileSync(join(SRC_ROOT, file), 'utf8'))
      expect([...fields.map((f) => f.id), ...problems], file).toEqual([])
    }
  })

  it('Workshop orders: every field and condition of the served grid schema is offered and sent (KAN-858)', () => {
    const schema = (gridSchemas as Record<string, GridSchemaRead>)['/v1/service-orders']
    const fields = buildServiceOrderFilterFields(t, schema)
    expect(fields.map((f) => f.id)).toEqual(schema.fields.map((f) => f.field))
    for (const field of schema.fields) {
      expectOffered(fields.find((f) => f.id === field.field)!, field.operators, field.field)
    }
    // The state offers every state the order has: «Rechnungsbereit» joined with KAN-816 (Anto, 2026-11-26).
    expect(fields.find((f) => f.id === 'state')!.options!.map((o) => o.value)).toEqual([
      'draft', 'accepted', 'ready_for_billing', 'cancelled',
    ])
    const apply: Mapper = (params, predicates) => applyServiceOrderFilters(params, predicates, fields)
    expect(unmapped(fields, apply, queryParamsOf(MAPPERS.applyServiceOrderFilters.endpoint))).toEqual([])
    const params = new URLSearchParams()
    applyServiceOrderFilters(
      params,
      [
        { id: 'a', fieldId: 'state', type: 'select', condition: 'is', value: 'ready_for_billing' },
        { id: 'b', fieldId: 'qualityCheckFailed', type: 'boolean', condition: 'is', value: true },
        { id: 'c', fieldId: 'costCeiling', type: 'number', condition: 'atLeast', value: 800 },
        { id: 'd', fieldId: 'invoiceRecipientLabel', type: 'text', condition: 'contains', value: 'Leasing' },
      ],
      fields,
    )
    expect(params.getAll('filter')).toEqual([
      'state:is:ready_for_billing',
      'qualityCheckFailed:is:true',
      'costCeiling:atLeast:800.00',
      'invoiceRecipientLabel:contains:Leasing',
    ])
  })

  it('Users: every field and condition of the served grid schema is offered and sent (KAN-461 PR-4b)', () => {
    const schema = (gridSchemas as Record<string, GridSchemaRead>)['/v1/dealerships/{dealership_id}/users']
    const fields = buildUserFilterFields(t, schema)
    expect(fields.map((f) => f.id)).toEqual(schema.fields.map((f) => f.field))
    for (const field of schema.fields) {
      expectOffered(fields.find((f) => f.id === field.field)!, field.operators, field.field)
    }
    // The stored status filters: «Einladung abgelaufen» is found under «Eingeladen».
    expect(fields.find((f) => f.id === 'status')!.options!.map((o) => o.value)).toEqual(['invited', 'active', 'suspended', 'deactivated'])
    const apply: Mapper = (params, predicates) => applyUserFilters(params, predicates, fields)
    expect(unmapped(fields, apply, queryParamsOf(MAPPERS.applyUserFilters.endpoint))).toEqual([])
    const params = new URLSearchParams()
    applyUserFilters(
      params,
      [
        { id: 'a', fieldId: 'role', type: 'select', condition: 'is', value: 'technician' },
        { id: 'b', fieldId: 'isDealerManager', type: 'boolean', condition: 'is', value: false },
        { id: 'c', fieldId: 'department', type: 'text', condition: 'contains', value: 'Werkstatt' },
        { id: 'd', fieldId: 'lastLoginAt', type: 'date', condition: 'moreThanDaysAgo', days: 90 },
      ],
      fields,
    )
    expect(params.getAll('filter')).toEqual([
      'role:is:technician',
      'isDealerManager:is:false',
      'department:contains:Werkstatt',
      'lastLoginAt:moreThanDaysAgo:90',
    ])
  })

  it('Support sessions: every field and condition of both served grid schemas is offered and sent (KAN-1231)', () => {
    for (const endpoint of ['/v1/dealerships/{dealership_id}/support-sessions', '/v1/platform/support-sessions']) {
      const schema = (gridSchemas as Record<string, GridSchemaRead>)[endpoint]
      const fields = buildSupportSessionFilterFields(t, schema)
      expect(fields.map((f) => f.id), endpoint).toEqual(schema.fields.map((f) => f.field))
      for (const field of schema.fields) {
        expectOffered(fields.find((f) => f.id === field.field)!, field.operators, `${endpoint} ${field.field}`)
      }
      const apply: Mapper = (params, predicates) => applySupportSessionFilters(params, predicates, fields)
      expect(unmapped(fields, apply, queryParamsOf(endpoint)), endpoint).toEqual([])
    }
    // The Betrieb's own log has no «Betrieb» column; the platform-wide one has.
    const own = (gridSchemas as Record<string, GridSchemaRead>)['/v1/dealerships/{dealership_id}/support-sessions']
    const everyBetrieb = (gridSchemas as Record<string, GridSchemaRead>)['/v1/platform/support-sessions']
    expect(own.fields.map((f) => f.field)).not.toContain('dealershipName')
    expect(everyBetrieb.fields.map((f) => f.field)).toContain('dealershipName')
    const fields = buildSupportSessionFilterFields(t, everyBetrieb)
    expect(fields.find((f) => f.id === 'state')!.options!.map((o) => o.value)).toEqual(['running', 'staff', 'user', 'timeout'])
    const params = new URLSearchParams()
    applySupportSessionFilters(
      params,
      [
        { id: 'a', fieldId: 'state', type: 'select', condition: 'isNot', value: 'running' },
        { id: 'b', fieldId: 'staffName', type: 'text', condition: 'contains', value: 'Petra' },
        { id: 'c', fieldId: 'endedAt', type: 'date', condition: 'inTheLastDays', days: 7 },
      ],
      fields,
    )
    expect(params.getAll('filter')).toEqual(['state:isNot:running', 'staffName:contains:Petra', 'endedAt:inTheLastDays:7'])
  })

  it('Changes by Nexotec: every field and condition of the served grid schema is offered and sent (KAN-914)', () => {
    const endpoint = '/v1/dealerships/{dealership_id}/staff-changes'
    const schema = (gridSchemas as Record<string, GridSchemaRead>)[endpoint]
    const fields = buildSupportSessionFilterFields(t, schema)
    expect(fields.map((f) => f.id)).toEqual(['createdAt', 'staffName', 'area', 'kind', 'reason'])
    for (const field of schema.fields) expectOffered(fields.find((f) => f.id === field.field)!, field.operators, field.field)
    const apply: Mapper = (params, predicates) => applySupportSessionFilters(params, predicates, fields)
    expect(unmapped(fields, apply, queryParamsOf(endpoint))).toEqual([])
  })

  it('Valuations: every field and condition of the served grid schema is offered and sent (KAN-461 PR-4a)', () => {
    const schema = (gridSchemas as Record<string, GridSchemaRead>)['/v1/valuations']
    const fields = buildValuationFilterFields(t, schema)
    expect(fields.map((f) => f.id)).toEqual(schema.fields.map((f) => f.field))
    for (const field of schema.fields) {
      expectOffered(fields.find((f) => f.id === field.field)!, field.operators, field.field)
    }
    // The status is worked out (draft, valid, expired, used) and still filters and sorts (U-10).
    expect(fields.find((f) => f.id === 'status')!.options!.map((o) => o.value)).toEqual(['draft', 'valid', 'expired', 'used'])
    const apply: Mapper = (params, predicates) => applyValuationFilters(params, predicates, fields)
    expect(unmapped(fields, apply, queryParamsOf(MAPPERS.applyValuationFilters.endpoint))).toEqual([])
    const params = new URLSearchParams()
    applyValuationFilters(
      params,
      [
        { id: 'a', fieldId: 'status', type: 'select', condition: 'isNot', value: 'used' },
        { id: 'b', fieldId: 'finalOffer', type: 'number', condition: 'between', value: 5000, valueTo: 12000 },
        { id: 'c', fieldId: 'vehicleMake', type: 'text', condition: 'equals', value: 'Skoda' },
        { id: 'd', fieldId: 'validUntil', type: 'date', condition: 'inTheLastDays', days: 7 },
      ],
      fields,
    )
    expect(params.getAll('filter')).toEqual([
      'status:isNot:used',
      'finalOffer:between:5000.00,12000.00',
      'vehicleMake:equals:Skoda',
      'validUntil:inTheLastDays:7',
    ])
  })

  it('Sales: every field and condition of the served grid schema is offered and sent (KAN-461 PR-4c)', () => {
    const schema = (gridSchemas as Record<string, GridSchemaRead>)['/v1/sales/deals']
    const fields = buildSalesDealFilterFields(t, schema)
    expect(fields.map((f) => f.id)).toEqual(schema.fields.map((f) => f.field))
    for (const field of schema.fields) {
      expectOffered(fields.find((f) => f.id === field.field)!, field.operators, field.field)
    }
    // One «Offen» finds an open offer and a pending contract; a draft is never on the list.
    expect(fields.find((f) => f.id === 'status')!.options!.map((o) => o.value)).toEqual(['open', 'confirmed', 'invoiced', 'cancelled'])
    const apply: Mapper = (params, predicates) => applySalesDealFilters(params, predicates, fields)
    expect(unmapped(fields, apply, queryParamsOf(MAPPERS.applySalesDealFilters.endpoint))).toEqual([])
    const params = new URLSearchParams()
    applySalesDealFilters(
      params,
      [
        { id: 'a', fieldId: 'status', type: 'select', condition: 'isNot', value: 'cancelled' },
        { id: 'b', fieldId: 'margin', type: 'number', condition: 'between', value: 0, valueTo: 1500 },
        { id: 'c', fieldId: 'ownerLabel', type: 'text', condition: 'equals', value: 'Meier Beat' },
        { id: 'd', fieldId: 'contractSignedAt', type: 'date', condition: 'inTheLastDays', days: 30 },
      ],
      fields,
    )
    expect(params.getAll('filter')).toEqual([
      'status:isNot:cancelled',
      'margin:between:0.00,1500.00',
      'ownerLabel:equals:Meier Beat',
      'contractSignedAt:inTheLastDays:30',
    ])
  })

  it('Catalogue: every offered field and condition is sent, and the URL scope matches what is offered (KAN-461 PR-4d)', () => {
    const schema = (gridSchemas as Record<string, GridSchemaRead>)['/v1/catalogue/variants']
    const facets = {
      coded: Object.fromEntries(Object.keys(FACET_LIST_CODE).map((f) => [f, [{ valueCode: 'x', count: 1 }]])),
    } as unknown as CatalogueFacetsRead
    const fields = buildCatalogueFilterFields(t, schema, facets, (_l, v) => v)
    const apply: Mapper = (params, predicates) => applyCatalogueFilters(params, predicates, fields)
    expect(unmapped(fields, apply, queryParamsOf(MAPPERS.applyCatalogueFilters.endpoint))).toEqual([])
    const scope = (list: FilterFieldDef[]) => list.map((f) => [f.id, f.type, conditionsForField(f)])
    expect(scope(fields)).toEqual(scope(catalogueFilterScope(schema)))
    // Every served field with a condition is offered with exactly the served conditions, but for two named
    // differences: a coded value is offered as «ist» and sent as `equals`, and a number leaves out
    // «grösser/kleiner als» (a saved one means «mindestens»/«höchstens», KAN-458).
    for (const field of schema.fields.filter((f) => f.operators.length > 0)) {
      const offered = fields.find((f) => f.id === field.field)
      expect(offered, field.field).toBeDefined()
      const expected = field.field in FACET_LIST_CODE
        ? ['is']
        : field.operators.filter((op) => !(field.type === 'number' || field.type === 'money') || !CATALOGUE_UNOFFERED_NUMBER_CONDITIONS.includes(op))
      expect([...conditionsForField(offered!)].sort(), field.field).toEqual([...expected].sort())
    }
    expect(fields.map((f) => f.id)).not.toContain('trim')
    const params = new URLSearchParams()
    apply(params, [
      { id: 'a', fieldId: 'fuelType', type: 'select', condition: 'is', value: 'diesel' },
      { id: 'b', fieldId: 'basePrice', type: 'number', condition: 'between', value: 30000, valueTo: 40000 },
      { id: 'c', fieldId: 'year', type: 'number', condition: 'atLeast', value: 2019 },
    ])
    expect(params.getAll('filter')).toEqual(['fuelType:equals:diesel', 'basePrice:between:30000.00,40000.00'])
    expect(params.get('yearMin')).toBe('2019')
  })

  it('reads the endpoints\' declared query parameters from schema.d.ts', () => {
    // KAN-461: `filter` is the grid's one parameter; the four hand-wired
    // ones stay one release as deprecated aliases the SPA no longer sends.
    // KAN-1054: `updatedSince` is the incremental-sync filter for API consumers, not a grid
    // filter; the stock grid never offers or sends it.
    expect(queryParamsOf('/v1/inventory/stock-items')).toEqual(
      new Set([
        'q', 'filter', 'lifecycle_status', 'condition', 'lifecycle_status_not', 'condition_not', 'sort',
        // KAN-1205: where `q` looks («Kundenansicht»: the car's name and colour only).
        'searchIn',
        'limit', 'cursor',
        'updatedSince',
      ]),
    )
    // KAN-476: the exclusions «ist nicht» is sent as.
    expect(queryParamsOf('/v1/contacts')).toContain('advisorUserIdNot')
    expect(queryParamsOf('/v1/contacts')).toContain('updated_more_than_days_ago')
    // KAN-461 PR-4d: the catalogue's column filters are the layer's `filter`; the year range stays.
    expect(queryParamsOf('/v1/catalogue/variants')).toContain('filter')
    expect(queryParamsOf('/v1/catalogue/variants')).toContain('yearMin')
    expect(queryParamsOf('/v1/catalogue/variants')).not.toContain('psMin')
    expect(queryParamsOf('/v1/catalogue/variants')).not.toContain('fuelTypeNot')
    // KAN-1250: the per-field parameters are retired; `filter` is the one way to filter a column.
    for (const retired of [
      'fuelType', 'bodyStyle', 'drivetrain', 'transmission', 'kwMin', 'kwMax', 'displacementCcmMin',
      'displacementCcmMax', 'doorsMin', 'doorsMax', 'seatsMin', 'seatsMax',
    ]) {
      expect(queryParamsOf('/v1/catalogue/variants'), retired).not.toContain(retired)
    }
  })

  it('no mapper drops a predicate with continue', () => {
    const found = [...Object.entries(MAPPERS), ...Object.entries(BROWSER_FILTERS)].flatMap(([name, { module }]) =>
      continuesIn(module, readFileSync(join(SRC_ROOT, module), 'utf8'), name),
    )
    expect(found).toEqual([])
  })

  it('Parts articles: every field and condition of the served grid schema is offered and sent (KAN-963)', () => {
    const schema = (gridSchemas as Record<string, GridSchemaRead>)['/v1/dealerships/{dealership_id}/parts/articles']
    const fields = buildArticleFilterFields(t, schema)
    expect(fields.map((f) => f.id)).toEqual(schema.fields.map((f) => f.field))
    for (const field of schema.fields) {
      expectOffered(fields.find((f) => f.id === field.field)!, field.operators, field.field)
    }
    const apply: Mapper = (params, predicates) => applyArticleFilters(params, predicates, fields)
    expect(unmapped(fields, apply, queryParamsOf(MAPPERS.applyArticleFilters.endpoint))).toEqual([])
    const params = new URLSearchParams()
    applyArticleFilters(
      params,
      [
        { id: 'a', fieldId: 'kind', type: 'select', condition: 'is', value: 'stock' },
        { id: 'b', fieldId: 'name', type: 'text', condition: 'contains', value: 'brems' },
      ],
      fields,
    )
    expect(params.getAll('filter')).toEqual(['kind:is:stock', 'name:contains:brems'])
  })

  it('Parts suppliers (T14): every offered field and condition is applied in the browser (KAN-1070)', () => {
    const fields = buildSupplierFilterFields(t)
    const columns = ['name', 'accountNumber', 'orderCutoff', 'deliveryTimes', 'shopUrl', 'orderEmail', 'returnDays', 'oldPartsReturnDays']
    // Every column is filterable (Anto, 2026-10-26).
    expect(fields.map((f) => f.id)).toEqual(columns)
    const empty: PartsSupplierRead = {
      contactId: 'c', name: 'n', accountNumber: null, orderCutoff: null, deliveryTimes: null, shopUrl: null,
      orderEmail: null, returnDays: null, oldPartsReturnDays: null, isSupplier: true, version: 1,
    }
    const rowWith = (fieldId: string, value: unknown) => ({ ...empty, [fieldId]: value }) as PartsSupplierRead
    expect(unappliedInBrowser(fields, (rows, predicates) => filterSuppliers(rows, predicates, fields, 'de-CH'), rowWith)).toEqual([])
  })

  it('Standorte: every column filters, and every offered field and condition is applied in the browser (KAN-1207)', () => {
    const fields = buildLocationFilterFields(t)
    const columns = [
      'name', 'code', 'types', 'address', 'canton', 'country', 'phone', 'contactPerson', 'email', 'leadEmail', 'geo', 'holidayCalendar', 'letterhead',
      'validFrom', 'validTo', 'updatedAt', 'status',
    ]
    // Every column is filterable (Anto, 2026-10-26): the page's seventeen columns, by their ids.
    expect([...fields.map((f) => f.id)].sort()).toEqual([...columns].sort())
    // A row carries the value under test on the field it reads: the worked-out texts through `shown`,
    // the rest on the row itself.
    const worked = new WeakMap<LocationRead, Record<string, unknown>>()
    const shownText = (fieldId: string) => (row: LocationRead) => (worked.get(row)?.[fieldId] as string | null | undefined) ?? null
    const shown = {
      types: (row: LocationRead) => shownText('types')(row) ?? '',
      address: (row: LocationRead) => shownText('address')(row) ?? '',
      geo: shownText('geo'),
      holidayCalendar: (row: LocationRead) => shownText('holidayCalendar')(row) ?? '',
      letterhead: shownText('letterhead'),
    }
    const onRow: Record<string, keyof LocationRead> = {
      name: 'name', code: 'code', canton: 'addressCanton', country: 'addressCountry', phone: 'phone', contactPerson: 'contactPerson',
      email: 'email', leadEmail: 'leadEmail', validFrom: 'validFrom', validTo: 'validTo', updatedAt: 'updatedAt',
    }
    const empty = location({ name: '', code: null, addressCanton: null, addressCountry: null, phone: null, contactPerson: null, email: null, leadEmail: null, validFrom: null, validTo: null })
    const rowWith = (fieldId: string, value: unknown): LocationRead => {
      if (fieldId === 'status') return { ...empty, isActive: value === null ? false : value === 'active' }
      if (fieldId in onRow) return { ...empty, [onRow[fieldId]]: value } as LocationRead
      const row = { ...empty }
      worked.set(row, { [fieldId]: value })
      return row
    }
    expect(unappliedInBrowser(fields, (rows, predicates) => filterLocations(rows, predicates, fields, shown, 'de-CH'), rowWith)).toEqual([])
  })

  it('Reference data: every column filters, and every offered field and condition is applied in the browser (KAN-1207)', () => {
    const fields = buildReferenceFilterFields(t, (field) => field)
    // Every column is filterable (Anto, 2026-10-26): the page's ten columns, by their ids.
    expect(fields.map((f) => f.id)).toEqual(['code', 'labelDe', 'labelFr', 'labelIt', 'labelEn', 'status', 'active', 'sortOrder', 'createdAt', 'updatedAt'])
    const empty: ReferenceValueRead = {
      listCode: 'fuel_type', valueCode: 'v', labelDe: 'a', labelFr: 'b', labelIt: 'c', labelEn: 'd', active: true, sortOrder: 0,
      createdAt: '2026-01-01T12:00:00Z', updatedAt: '2026-01-01T12:00:00Z', version: 1,
    } as ReferenceValueRead
    // A date field's sample is a calendar day: written as noon UTC, its Zurich day is that day.
    const instant = (value: unknown) => (typeof value === 'string' ? `${value}T12:00:00Z` : null)
    const rowWith = (fieldId: string, value: unknown): ReferenceValueRead => {
      switch (fieldId) {
        case 'code': return { ...empty, valueCode: value as string }
        case 'status': return value === 'missing' ? { ...empty, labelIt: '' } : value === null ? { ...empty, labelIt: '' } : empty
        case 'active': return { ...empty, active: value === 'yes' }
        case 'createdAt': return { ...empty, createdAt: instant(value) as string }
        case 'updatedAt': return { ...empty, updatedAt: instant(value) as string }
        default: return { ...empty, [fieldId]: value } as ReferenceValueRead
      }
    }
    expect(unappliedInBrowser(fields, (rows, predicates) => filterReferenceValues(rows, predicates, fields, 'de-CH'), rowWith)).toEqual([])
  })

  it('Standard texts: every column filters, and every offered field and condition is applied in the browser (KAN-1207)', () => {
    const fields = buildStandardTextFilterFields(t)
    // Every column is filterable (Anto, 2026-10-26): the page's eight columns, by their ids.
    expect(fields.map((f) => f.id)).toEqual(['title', 'code', 'appliesTo', 'slot', 'source', 'languages', 'default', 'updatedAt'])
    const version = (overrides: Record<string, unknown> = {}) =>
      ({ title: 'a', isDefault: false, updatedAt: '2026-01-01T12:00:00Z', source: 'platform_seed', ...overrides }) as never
    const entry = (languages: number, overrides: Record<string, unknown> = {}, seed = true): TextEntry => ({
      code: 'c', category: 'document', appliesTo: 'offer', slot: 'intro',
      languages: Object.fromEntries((['de', 'fr', 'it', 'en'] as const).map((language, i) => [
        language,
        i < languages ? (seed ? { seed: version(overrides), own: null } : { seed: null, own: version(overrides) }) : { seed: null, own: null },
      ])) as TextEntry['languages'],
    })
    const rowWith = (fieldId: string, value: unknown): TextEntry => {
      switch (fieldId) {
        case 'title': return entry(4, { title: value ?? '' })
        case 'code': return { ...entry(4), code: value as string }
        case 'appliesTo': return { ...entry(4), appliesTo: (value ?? 'invoice') as TextEntry['appliesTo'] }
        case 'slot': return { ...entry(4), slot: (value ?? 'closing') as TextEntry['slot'] }
        // template: the seed only; own: the Betrieb's text only; null: neither in any language, so «own» too.
        case 'source': return value === 'own' || value === null ? entry(1, {}, false) : value === 'template' ? entry(1) : { ...entry(1), languages: { ...entry(1).languages, de: { seed: version(), own: version() } } }
        // The count of languages holding a text. The guard's numbers (5, 1, 100) pass the four a real text can have,
        // so this entry is not a real one: it holds that many language slots, which `languageCount` counts.
        case 'languages': return { ...entry(0), languages: Object.fromEntries(Array.from({ length: typeof value === 'number' ? value : 0 }, (_, i) => [`l${i}`, { seed: version(), own: null }])) as unknown as TextEntry['languages'] }
        case 'default': return entry(4, { isDefault: value === 'yes' })
        // A date field's sample is a calendar day: written as noon UTC, its Zurich day is that day.
        case 'updatedAt': return typeof value === 'string' ? entry(4, { updatedAt: `${value}T12:00:00Z` }) : entry(0)
        default: return entry(4)
      }
    }
    expect(unappliedInBrowser(fields, (rows, predicates) => filterStandardTexts(rows, predicates, fields, 'de', 'de-CH'), rowWith)).toEqual([])
  })

  it('UI strings: every column filters, and every offered field and condition is applied in the browser over the whole result (KAN-1207, ADR-430)', () => {
    const fields = buildUiStringFilterFields(t, ['sample', 'other'])
    // Every column is filterable (Anto, 2026-10-26): the panel's seven columns by their ids, and «Bearbeitet».
    expect(fields.map((f) => f.id)).toEqual(['key', 'namespace', 'de', 'fr', 'it', 'en', 'edited', 'updatedAt'])
    const value = (language: string, overrides: Record<string, unknown> = {}) =>
      ({ namespace: 'n', key: 'k', language, value: 'v', seedValue: 'v', source: 'bundle_seed', version: 1, updatedAt: '2026-01-01T12:00:00Z', ...overrides }) as never
    const item = (overrides: Partial<Record<string, unknown>> = {}, valueOverrides: Record<string, unknown> = {}): UiTranslationKeyRead =>
      ({ namespace: 'n', key: 'k', de: value('de', valueOverrides), fr: value('fr', valueOverrides), it: value('it', valueOverrides), en: value('en', valueOverrides), ...overrides }) as UiTranslationKeyRead
    const rowWith = (fieldId: string, sample: unknown): UiTranslationKeyRead => {
      switch (fieldId) {
        // The key cell is `namespace.key`, always dotted: the row holds the sample as its key in area «n», and the
        // case below asks for «n.<sample>» — the key a user would type for it.
        case 'key': return item({ key: sample ?? '' })
        case 'namespace': return item({ namespace: sample ?? '' })
        case 'de': case 'fr': case 'it': case 'en': return item({ [fieldId]: sample === null ? null : value(fieldId, { value: sample }) })
        case 'edited': return sample === 'yes' ? item({}, { source: 'platform' }) : item()
        // A date field's sample is a calendar day: written as noon UTC, its Zurich day is that day.
        case 'updatedAt': return typeof sample === 'string' ? item({}, { updatedAt: `${sample}T12:00:00Z` }) : item({ de: null, fr: null, it: null, en: null })
        default: return item()
      }
    }
    const asTyped = (predicates: FilterPredicate[]) =>
      predicates.map((p) => (p.fieldId === 'key' && typeof p.value === 'string' ? { ...p, value: `n.${p.value}` } : p))
    expect(unappliedInBrowser(fields, (rows, predicates) => filterUiStrings(rows, asTyped(predicates), fields, 'de-CH'), rowWith)).toEqual([])
  })

  it('Standard-text templates: every column filters, and every offered field and condition is applied in the browser (KAN-1207)', () => {
    const fields = buildStandardTextSeedFilterFields(t)
    // Every column is filterable (Anto, 2026-10-26): the panel's ten columns, by their ids.
    expect(fields.map((f) => f.id)).toEqual(['code', 'target', 'category', 'appliesTo', 'slot', 'de', 'fr', 'it', 'en', 'updatedAt'])
    const seed = (language: string, overrides: Record<string, unknown> = {}) =>
      ({ id: language, language, title: 't', body: 'b', shippedTitle: 't', shippedBody: 'b', edited: false, active: true, version: 1, updatedAt: '2026-01-01T12:00:00Z', updatedBy: null, ...overrides }) as never
    const group = (overrides: Record<string, unknown> = {}, seedOverrides: Record<string, unknown> = {}): StandardTextSeedGroup =>
      ({ code: 'c', category: 'document', appliesTo: 'offer', slot: 'intro', de: seed('de', seedOverrides), fr: seed('fr', seedOverrides), it: seed('it', seedOverrides), en: seed('en', seedOverrides), ...overrides }) as StandardTextSeedGroup
    // «Verwendung» reads category · use · position: the row holds the sample as a code-free target by its translation key.
    const target = (value: unknown) => ({ category: value ?? 'x', appliesTo: 'y', slot: 'z' })
    const rowWith = (fieldId: string, sample: unknown): StandardTextSeedGroup => {
      switch (fieldId) {
        case 'code': return group({ code: sample ?? '' })
        case 'target': return group(target(sample))
        case 'category': case 'appliesTo': case 'slot': return group({ [fieldId]: sample ?? 'none' })
        case 'de': case 'fr': case 'it': case 'en': return group({ [fieldId]: sample === null ? null : seed(fieldId, { title: sample }) })
        // A date field's sample is a calendar day: written as noon UTC, its Zurich day is that day.
        case 'updatedAt': return typeof sample === 'string' ? group({}, { updatedAt: `${sample}T12:00:00Z` }) : group({ de: null, fr: null, it: null, en: null })
        default: return group()
      }
    }
    // The cell's text is built from translations; this `t` hands back the key, so «Verwendung» reads
    // `standardTexts.category.<sample> · …`, and the case asks for the same text.
    const keyT = (key: string) => key
    const asTyped = (predicates: FilterPredicate[]) =>
      predicates.map((p) => (p.fieldId === 'target' && typeof p.value === 'string' ? { ...p, value: `standardTexts.category.${p.value} · standardTexts.appliesTo.y · standardTexts.slot.z` } : p))
    expect(unappliedInBrowser(fields, (rows, predicates) => filterStandardTextSeeds(rows, asTyped(predicates), fields, keyT, 'de-CH'), rowWith)).toEqual([])
  })

  it('Missing-key log: every column filters, and every offered field and condition is applied in the browser (KAN-1207)', () => {
    const fields = buildMissingTranslationFilterFields(t)
    // Every column is filterable (Anto, 2026-10-26): the log's five columns, by their ids.
    expect(fields.map((f) => f.id)).toEqual(['key', 'language', 'count', 'first', 'last'])
    const report: MissingTranslationRead = { key: 'k', language: 'de', reportCount: 1, firstReportedAt: '2026-01-01T12:00:00Z', lastReportedAt: '2026-01-01T12:00:00Z' }
    // A date field's sample is a calendar day: written as noon UTC, its Zurich day is that day.
    const instant = (value: unknown) => (typeof value === 'string' ? `${value}T12:00:00Z` : null)
    const rowWith = (fieldId: string, value: unknown): MissingTranslationRead => {
      switch (fieldId) {
        case 'key': return { ...report, key: (value ?? '') as string }
        case 'language': return { ...report, language: (value ?? 'none') as MissingTranslationRead['language'] }
        case 'count': return { ...report, reportCount: value as number }
        case 'first': return { ...report, firstReportedAt: instant(value) as string }
        case 'last': return { ...report, lastReportedAt: instant(value) as string }
        default: return report
      }
    }
    expect(unappliedInBrowser(fields, (rows, predicates) => filterMissingTranslations(rows, predicates, fields, 'de-CH'), rowWith)).toEqual([])
  })

  it('Brands: every column filters, and every offered field and condition is applied in the browser (KAN-1207)', () => {
    const fields = buildBrandFilterFields(t)
    // Every column is filterable (Anto, 2026-10-26): the list's four columns, by their ids.
    expect(fields.map((f) => f.id)).toEqual(['displayName', 'code', 'updatedAt', 'createdAt'])
    const brand = { id: 'b', code: 'c', displayName: 'n', version: 1, createdAt: '2026-01-01T12:00:00Z', updatedAt: '2026-01-01T12:00:00Z' } as BrandRead
    // A date field's sample is a calendar day: written as noon UTC, its Zurich day is that day.
    const instant = (value: unknown) => (typeof value === 'string' ? `${value}T12:00:00Z` : null)
    const rowWith = (fieldId: string, value: unknown): BrandRead => {
      switch (fieldId) {
        case 'updatedAt': case 'createdAt': return { ...brand, [fieldId]: instant(value) } as BrandRead
        default: return { ...brand, [fieldId]: value ?? '' } as BrandRead
      }
    }
    expect(unappliedInBrowser(fields, (rows, predicates) => filterBrands(rows, predicates, fields, 'de-CH'), rowWith)).toEqual([])
  })

  it('Mapping gaps: every column filters, and every offered field and condition is applied in the browser (KAN-1207)', () => {
    const fields = buildMappingGapFilterFields(t)
    // Every column is filterable (Anto, 2026-10-26): the queue's six value columns, by their ids; «Zuordnen» is an action.
    expect(fields.map((f) => f.id)).toEqual(['provider', 'vehicleKind', 'codeGroup', 'providerCode', 'occurrences', 'lastSeenAt'])
    const gap = {
      id: 'g', provider: 'p', vehicleKind: 'k', codeGroup: 'c', providerCode: 'x', occurrences: 1,
      firstSeenAt: '2026-01-01T12:00:00Z', lastSeenAt: '2026-01-01T12:00:00Z', resolved: false, resolvedAt: null,
    } as unknown as MappingGapRead
    // A date field's sample is a calendar day: written as noon UTC, its Zurich day is that day.
    const rowWith = (fieldId: string, value: unknown): MappingGapRead => {
      switch (fieldId) {
        case 'lastSeenAt': return { ...gap, lastSeenAt: typeof value === 'string' ? `${value}T12:00:00Z` : null } as unknown as MappingGapRead
        case 'occurrences': return { ...gap, occurrences: value ?? null } as unknown as MappingGapRead
        default: return { ...gap, [fieldId]: value ?? '' } as MappingGapRead
      }
    }
    expect(unappliedInBrowser(fields, (rows, predicates) => filterMappingGaps(rows, predicates, fields, 'de-CH'), rowWith)).toEqual([])
  })

  it('Exports: every column filters on both hosts, and every offered field and condition is applied in the browser (KAN-1207)', () => {
    // Every column is filterable (Anto, 2026-10-26): the manager's list, and the platform's with the kind and the reason.
    expect(buildExportFilterFields(t, false).map((f) => f.id)).toEqual(['createdAt', 'status', 'producedAt', 'downloadExpiresAt', 'byteSize', 'acknowledgedAt'])
    expect(buildExportFilterFields(t, true).map((f) => f.id)).toEqual(['createdAt', 'kind', 'reason', 'status', 'producedAt', 'downloadExpiresAt', 'byteSize', 'acknowledgedAt'])
    const row = {
      id: 'e', dealershipId: 'd', kind: 'self_service', status: 'ready', reason: 'r', requestedBy: 'u', version: 1, byteSize: 1,
      createdAt: '2026-01-01T12:00:00Z', producedAt: '2026-01-01T12:00:00Z', downloadExpiresAt: '2026-01-01T12:00:00Z',
      acknowledgedAt: '2026-01-01T12:00:00Z', acknowledgedBy: null, expiredAt: null, failureReason: null,
    } as ExportRead
    // A date field's sample is a calendar day: written as noon UTC, its Zurich day is that day. «Download bis» is read
    // while the export is ready, as its cell shows it.
    const rowWith = (fieldId: string, value: unknown): ExportRead => {
      switch (fieldId) {
        case 'createdAt': case 'producedAt': case 'downloadExpiresAt': case 'acknowledgedAt':
          return { ...row, [fieldId]: typeof value === 'string' ? `${value}T12:00:00Z` : null } as ExportRead
        case 'reason': return { ...row, reason: (value as string | null) ?? null }
        // «Grösse» filters in megabytes, as its cell shows the size: the sample is a size of that many megabytes.
        case 'byteSize': return { ...row, byteSize: typeof value === 'number' ? value * 1024 * 1024 : null }
        default: return { ...row, [fieldId]: value } as ExportRead
      }
    }
    for (const showKind of [false, true]) {
      const fields = buildExportFilterFields(t, showKind)
      expect(unappliedInBrowser(fields, (rows, predicates) => filterExports(rows, predicates, fields, 'de-CH'), rowWith)).toEqual([])
    }
  })

  it('Account recovery: every column filters, and every offered field and condition is applied in the browser (KAN-1207)', () => {
    const fields = buildRecoveryFilterFields(t)
    // Every column is filterable (Anto, 2026-10-26): the result's eight columns, by their ids.
    expect(fields.map((f) => f.id)).toEqual(['name', 'betrieb', 'status', 'roles', 'lockout', 'password', 'mfa', 'sessions'])
    const user = {
      id: 'u', dealershipId: 'd', email: 'a@b.ch', firstName: 'A', lastName: 'B', status: 'active', isDealerManager: false, isPlatformStaff: false,
      version: 1, dealershipName: 'X', lockedUntil: null, failedLoginAttempts: 0, hasPassword: true, mfaEnrolled: true, openSessions: 1,
    } as unknown as RecoveryUserRead
    // A choice's sample is one of its values; each row is built so its cell shows the sample.
    const rowWith = (fieldId: string, value: unknown): RecoveryUserRead => {
      switch (fieldId) {
        case 'name': return { ...user, firstName: '', lastName: (value as string | null) ?? '', email: '' } as RecoveryUserRead
        case 'betrieb': return { ...user, dealershipName: value ?? null } as RecoveryUserRead
        case 'roles': return { ...user, isDealerManager: value === 'manager' || value === 'both', isPlatformStaff: value === 'staff' || value === 'both' }
        case 'lockout': return { ...user, lockedUntil: value === 'locked' ? '2026-12-25T12:00:00Z' : null, failedLoginAttempts: value === 'attempts' ? 2 : 0 }
        case 'password': return { ...user, hasPassword: value === 'set' }
        case 'mfa': return { ...user, mfaEnrolled: value === 'enrolled' }
        case 'sessions': return { ...user, openSessions: value ?? null } as unknown as RecoveryUserRead
        default: return { ...user, [fieldId]: value } as RecoveryUserRead
      }
    }
    expect(unappliedInBrowser(fields, (rows, predicates) => filterRecoveryUsers(rows, predicates, fields, 'de-CH'), rowWith)).toEqual([])
  })

  it('All businesses: every offered field and condition is applied in the browser (KAN-914)', () => {
    const fields = buildDealershipFilterFields(t)
    expect(fields.map((f) => f.id)).toEqual(['name', 'legalName', 'place', 'uid', 'status', 'createdAt'])
    const betrieb = {
      id: 'd', legalName: 'X AG', tradeName: 'X', uid: 'CHE-1', status: 'active', createdAt: '2026-01-01T12:00:00Z',
      address: { postalCode: '8000', locality: 'Zürich' },
    } as unknown as DealershipRead
    const rowWith = (fieldId: string, value: unknown): DealershipRead => {
      switch (fieldId) {
        case 'name': return { ...betrieb, tradeName: null, legalName: (value as string | null) ?? '' }
        case 'place': return { ...betrieb, address: { ...betrieb.address, postalCode: '', locality: (value as string | null) ?? '' } }
        case 'createdAt': return { ...betrieb, createdAt: typeof value === 'string' ? `${value}T12:00:00Z` : '1970-01-01T12:00:00Z' }
        default: return { ...betrieb, [fieldId]: value } as DealershipRead
      }
    }
    expect(unappliedInBrowser(fields, (rows, predicates) => filterDealerships(rows, predicates, fields, 'de-CH'), rowWith)).toEqual([])
  })

  it('Platform users: every offered field and condition is applied in the browser (KAN-1207)', () => {
    const fields = buildStaffFilterFields(t)
    // Every column is filterable (Anto, 2026-10-26): the list's six columns, by their ids.
    expect(fields.map((f) => f.id)).toEqual(['name', 'email', 'status', 'home', 'mfa', 'session'])
    const entry = {
      id: 's', email: 'a@b.ch', firstName: 'A', lastName: 'B', status: 'active', homeDealershipId: 'd', homeDealershipName: 'X',
      inPlatformTenant: true, mfaEnrolled: true, runningSupportSessionId: null, version: 1,
    } as unknown as PlatformStaffEntry
    // A choice's sample is one of its values; each row is built so its cell shows the sample.
    const rowWith = (fieldId: string, value: unknown): PlatformStaffEntry => {
      switch (fieldId) {
        case 'name': return { ...entry, firstName: '', lastName: (value as string | null) ?? '' }
        case 'email': return { ...entry, email: (value as string | null) ?? '' }
        case 'home': return { ...entry, inPlatformTenant: false, homeDealershipName: (value as string | null) ?? '' }
        case 'mfa': return { ...entry, mfaEnrolled: value === 'yes' }
        case 'session': return { ...entry, runningSupportSessionId: value === 'running' ? 'ss-1' : null }
        default: return { ...entry, [fieldId]: value } as PlatformStaffEntry
      }
    }
    expect(unappliedInBrowser(fields, (rows, predicates) => filterStaff(rows, predicates, fields, t, 'de-CH'), rowWith)).toEqual([])
  })

  it('The Wagenbuch: every offered field and condition is applied in the browser (KAN-1207)', () => {
    const fields = buildWagenbuchFilterFields(t)
    // Every column is filterable (Anto, 2026-10-26): the Wagenbuch's four columns, by their ids.
    expect(fields.map((f) => f.id)).toEqual(['occurredAt', 'category', 'amount', 'source'])
    const entry = {
      id: 'l', stockItemId: 's', category: 'reparatur', direction: 'cost', amount: '480.00', isAuto: false, sourceRef: '',
      occurredAt: '2026-03-12T10:00:00Z', createdAt: '2026-03-12T10:00:00Z',
    } as unknown as LedgerEntryRead
    // Each row is built so its cell shows the sample: the day in Zurich, the signed effect, the source.
    const rowWith = (fieldId: string, value: unknown): LedgerEntryRead => {
      switch (fieldId) {
        case 'occurredAt': return { ...entry, occurredAt: value ? `${value as string}T10:00:00Z` : '' }
        case 'amount': return { ...entry, direction: 'revenue', amount: value == null ? null : String(value) } as LedgerEntryRead
        case 'source': return { ...entry, isAuto: value === 'auto' }
        default: return { ...entry, [fieldId]: value } as LedgerEntryRead
      }
    }
    expect(unappliedInBrowser(fields, (rows, predicates) => filterWagenbuch(rows, predicates, fields, 'de-CH'), rowWith)).toEqual([])
  })

  it('Parts without an order (T11): every offered field and condition is applied in the browser (KAN-1006)', () => {
    const fields = buildWithoutOrderFilterFields(t)
    expect(fields.map((f) => f.id)).toEqual(['articleNumber', 'articleName', 'purchaseOrderNumber', 'supplierName', 'cameWithOrderNumber', 'locationName', 'quantity'])
    const empty: PartWithoutOrderRead = {
      id: 'r', cause: 'surplus', articleId: 'a', articleNumber: '', articleName: '', unit: 'Stk', locationId: 'l', locationName: '',
      purchaseOrderId: 'p', purchaseOrderNumber: '', supplierContactId: 's', supplierName: '', cameWithOrderNumber: null,
      quantity: '0', since: '2026-12-12T10:00:00Z', cost: null,
    }
    const rowWith = (fieldId: string, value: unknown) =>
      ({ ...empty, [fieldId]: fieldId === 'quantity' ? (value === null || value === undefined ? '' : String(value)) : value }) as PartWithoutOrderRead
    expect(unappliedInBrowser(fields, (rows, predicates) => filterPartsWithoutOrder(rows, predicates, fields, 'de-CH'), rowWith)).toEqual([])
  })

  // KAN-1106: Contact 360's three collection grids, each read whole; every column filters, a date by «ab» / «bis».
  it('Contact 360 «Fahrzeuge»: every offered field and condition is applied in the browser (KAN-1106)', () => {
    const fields = buildContactVehicleFilterFields(t)
    expect(fields.map((f) => f.id)).toEqual(['vin', 'vehicle', 'role', 'effectiveFrom', 'effectiveTo', 'otherParties'])
    const vehicle = { id: 'v', vin: null, vehicleNumber: null, make: null, model: null, modelYear: null, trim: null }
    const empty = { id: 'p', role: 'owner', effectiveFrom: '2026-01-01', effectiveTo: null, vehicle, otherParties: [], stockItem: null } as unknown as ContactVehicleRead
    const rowWith = (fieldId: string, value: unknown): ContactVehicleRead => {
      const text = value === null ? null : String(value)
      if (fieldId === 'vin') return { ...empty, vehicle: { ...vehicle, vin: text } }
      if (fieldId === 'vehicle') return { ...empty, vehicle: { ...vehicle, vehicleNumber: text } }
      if (fieldId === 'otherParties') {
        return { ...empty, otherParties: text === null ? [] : [{ contactId: 'o', role: 'keeper', displayName: text }] } as ContactVehicleRead
      }
      return { ...empty, [fieldId]: value } as ContactVehicleRead
    }
    expect(unappliedInBrowser(fields, (rows, predicates) => filterContactVehicles(rows, predicates, fields, 'de-CH'), rowWith)).toEqual([])
  })

  it('Contact 360 «Offerten & Verträge»: every offered field and condition is applied in the browser (KAN-1106)', () => {
    const fields = buildContactDealFilterFields(t)
    expect(fields.map((f) => f.id)).toEqual(['number', 'entityType', 'contactLabel', 'vehicleLabel', 'grossPrice', 'status', 'margin', 'updatedAt'])
    // A pending contract reads «Offen», as an open offer does (ADR-375).
    // No draft: it stands in no list (KAN-1695).
    expect(fields.find((f) => f.id === 'status')!.options!.map((o) => o.value)).toEqual(['open', 'confirmed', 'invoiced', 'cancelled'])
    const empty = {
      id: 'd', entityType: 'offer', number: '', status: 'open', contactLabel: null, vehicleLabel: null, grossPrice: null, margin: null,
      updatedAt: '2026-01-01T00:00:00Z', href: '/', offerId: 'd', contractId: null, ownerUserId: null, ownerLabel: null,
    } as unknown as ContactDealRow
    const rowWith = (fieldId: string, value: unknown) => ({ ...empty, [fieldId]: value }) as ContactDealRow
    expect(unappliedInBrowser(fields, (rows, predicates) => filterContactDeals(rows, predicates, fields, 'de-CH'), rowWith)).toEqual([])
    const pending = { ...empty, status: 'pending' } as ContactDealRow
    const open = [{ id: 's', fieldId: 'status', type: 'select' as const, condition: 'is', value: 'open' }]
    expect(filterContactDeals([pending], open, fields, 'de-CH')).toEqual([pending])
  })

  it('Contact 360 «Externe IDs»: every offered field and condition is applied in the browser (KAN-1106)', () => {
    const fields = buildContactExternalIdFilterFields(t)
    expect(fields.map((f) => f.id)).toEqual(['systemName', 'externalId', 'createdAt'])
    const empty = { id: 'x', contactId: 'c', systemName: '', externalId: '', createdAt: '2026-01-01T00:00:00Z' } as unknown as ContactExternalIdRead
    const rowWith = (fieldId: string, value: unknown) => ({ ...empty, [fieldId]: value }) as ContactExternalIdRead
    expect(unappliedInBrowser(fields, (rows, predicates) => filterContactExternalIds(rows, predicates, fields, 'de-CH'), rowWith)).toEqual([])
  })

  it('Contact 360 «Verlauf»: every offered field and condition is applied in the browser (KAN-1106)', () => {
    const fields = buildContactHistoryFilterFields(t, [{ value: 'user-1', label: 'Beat Meier' }])
    expect(fields.map((f) => f.id)).toEqual(['action', 'actor', 'createdAt'])
    const empty = {
      id: 'e', entityType: 'contact', entityId: 'c', action: 'update', actorId: null, before: null, after: null, createdAt: '2026-01-01T00:00:00Z',
    } as unknown as AuditEventRead
    const rowWith = (fieldId: string, value: unknown) => ({ ...empty, [fieldId === 'actor' ? 'actorId' : fieldId]: value }) as AuditEventRead
    expect(unappliedInBrowser(fields, (rows, predicates) => filterContactHistory(rows, predicates, fields, 'de-CH'), rowWith)).toEqual([])
    // An instant is compared by its Zurich day: 23:30 UTC on the 11th is the 12th in Zurich.
    const lateEvening = { ...empty, createdAt: '2026-03-11T23:30:00Z' } as AuditEventRead
    const fromTwelfth = [{ id: 'd', fieldId: 'createdAt', type: 'date' as const, condition: 'onOrAfter', value: '2026-03-12' }]
    expect(filterContactHistory([lateEvening], fromTwelfth, fields, 'de-CH')).toEqual([lateEvening])
  })

  it('every covered grid renders a filter control and calls its mapper (KAN-1070: T14 and T15 «Artikel»)', () => {
    const found = Object.entries(COVERED_GRIDS).flatMap(([fileName, mapper]) => {
      const text = readFileSync(join(SRC_ROOT, fileName), 'utf8')
      const file = parse(fileName, text)
      const out: string[] = []
      if (!FILTER_CONTROL_PATTERN.test(text)) out.push(`${fileName} renders no filter control`)
      if (!calls(file, mapper)) out.push(`${fileName} does not call ${mapper}`)
      return out
    })
    expect(found).toEqual([])
  })

  it('every covered grid names a mapper whose behaviour this file runs above', () => {
    // A new grid is covered by adding its mapper to MAPPERS and a behaviour
    // case above — never by a COVERED_GRIDS entry alone.
    const BEHAVIOUR_TESTED = ['applyStockFilters', 'applyGroupStockFilters', 'applyContactFilters', 'applyVehicleFilters', 'applyCatalogueFilters', 'applyServiceOrderFilters', 'applyValuationFilters', 'applySalesDealFilters', 'applyArticleFilters', 'applyUserFilters', 'applySupportSessionFilters']
    const BROWSER_BEHAVIOUR_TESTED = ['filterSuppliers', 'filterPartsWithoutOrder', 'filterContactVehicles', 'filterContactDeals', 'filterContactExternalIds', 'filterContactHistory', 'filterLocations', 'filterReferenceValues', 'filterStandardTexts', 'filterUiStrings', 'filterStandardTextSeeds', 'filterMissingTranslations', 'filterBrands', 'filterMappingGaps', 'filterExports', 'filterDealerships', 'filterRecoveryUsers', 'filterStaff', 'filterWagenbuch']
    expect(Object.keys(MAPPERS).sort()).toEqual([...BEHAVIOUR_TESTED].sort())
    expect(Object.keys(BROWSER_FILTERS).sort()).toEqual([...BROWSER_BEHAVIOUR_TESTED].sort())
    expect([...new Set(Object.values(COVERED_GRIDS))].sort()).toEqual([...BEHAVIOUR_TESTED, ...BROWSER_BEHAVIOUR_TESTED].sort())
  })

  it('every grid that offers filter fields is covered, calls its mapper and narrows with offeredPredicates', () => {
    const found = collectFiles(SRC_ROOT).flatMap((full) =>
      coverageProblems(relative(SRC_ROOT, full).split('\\').join('/'), readFileSync(full, 'utf8'), COVERED_GRIDS),
    )
    expect(found).toEqual([])
  })
})

describe('the guard itself', () => {
  it('flags a browser filter that ignores a condition or cannot apply it (KAN-1070)', () => {
    const fields: FilterFieldDef[] = [{ id: 'name', label: 'Name', type: 'text', conditions: ['contains', 'equals'] }]
    const rowWith = (fieldId: string, value: unknown) => ({ [fieldId]: value })
    const keepsAll = (rows: object[]) => rows
    expect(unappliedInBrowser(fields, keepsAll, rowWith)).toEqual(['name:contains', 'name:equals'])
    const throwsOnEquals = (rows: object[], predicates: FilterPredicate[]) => {
      if (predicates[0].condition === 'equals') throw new Error('no')
      return rows.slice(0, 1)
    }
    expect(unappliedInBrowser(fields, throwsOnEquals, rowWith)).toEqual(['name:equals throws'])
  })

  it('flags an offered condition the mapper drops — the original Stock defect', () => {
    const fields: FilterFieldDef[] = [
      { id: 'condition', label: 'Zustand', type: 'select', options: [{ value: 'new', label: 'Neu' }] },
    ]
    const sendsNothing: Mapper = () => {}
    expect(unmapped(fields, sendsNothing)).toEqual(['condition:is', 'condition:isNot'])
  })

  it('flags an uncovered grid, and is not satisfied by a comment naming the calls', () => {
    const page = `
      // applyStockFilters(params, predicates); offeredPredicates(p, f)
      export function P() { return <GridFilterPanel fields={fields} predicates={predicates} /> }`
    expect(coverageProblems('pages/New.tsx', page, {})).toEqual([
      'pages/New.tsx offers filter fields but is not covered by grid-filters-are-applied.test.ts',
    ])
    expect(coverageProblems('pages/New.tsx', page, { 'pages/New.tsx': 'applyStockFilters' })).toEqual([
      'pages/New.tsx does not call applyStockFilters',
      'pages/New.tsx does not narrow its predicates with offeredPredicates',
    ])
  })

  it('flags a parameter the endpoint does not declare — the original defect one layer down', () => {
    const fields: FilterFieldDef[] = [{ id: 'fuelType', label: 'Fuel', type: 'select', conditions: ['is'] }]
    const sendsUnknown: Mapper = (params) => params.set('fuel_type', 'petrol')
    expect(unmapped(fields, sendsUnknown, queryParamsOf('/v1/inventory/stock-items'))).toEqual([
      'fuelType:is sends undeclared fuel_type',
    ])
  })

  it('flags a mapper that drops a predicate with continue', () => {
    const mapper = `export function applyX(params, predicates) {
      for (const p of predicates) { if (p.condition === 'isNot') continue; params.set(p.fieldId, p.value) }
    }`
    expect(continuesIn('x.ts', mapper, 'applyX')).toEqual(['x.ts:2 — applyX drops a predicate with continue'])
  })

  it('finds the new grid\'s surfaces: «Filter»\'s field list and the headings\' filter signs (KAN-1204 PR 3e)', () => {
    const uncovered = (f: string) => [`${f} offers filter fields but is not covered by grid-filters-are-applied.test.ts`]
    expect(coverageProblems('pages/P.tsx', 'const p = <GridFilterPanel fields={fields} predicates={ps} />', {})).toEqual(uncovered('pages/P.tsx'))
    expect(coverageProblems('pages/H.tsx', 'const h = <DataGrid columns={c} headingFilters={hf} />', {})).toEqual(uncovered('pages/H.tsx'))
  })

  it('judges a filter control fed by a spread as offering fields', () => {
    expect(coverageProblems('pages/Z.tsx', 'const z = <GridFilterPanel {...filterProps} />', {})).toEqual([
      'pages/Z.tsx offers filter fields but is not covered by grid-filters-are-applied.test.ts',
    ])
  })

  it('reports a shorthand column filter rather than skipping it', () => {
    const { problems } = columnFilterFields('p.tsx', "const c = { id: 'canton', meta: { filter } }")
    expect(problems).toEqual(['p.tsx:1 — a column filter must be an object literal on a column with a literal id'])
  })

  it('leaves a grid with an empty field list alone', () => {
    expect(coverageProblems('pages/X.tsx', 'const x = <GridFilterPanel fields={[]} predicates={[]} />', {})).toEqual([])
  })

  it('reports a column filter without a conditions list, and one that is not a literal', () => {
    const missing = columnFilterFields('p.tsx', "const c = { id: 'canton', meta: { filter: { type: 'select', param: 'canton' } } }")
    expect(missing.problems).toEqual(['p.tsx:1 — a column filter needs a literal type, param and conditions list'])
    const built = columnFilterFields('p.tsx', "const c = { id: 'canton', meta: { filter: cantonFilter } }")
    expect(built.problems).toEqual(['p.tsx:1 — a column filter must be an object literal on a column with a literal id'])
  })

  it('keys a column filter by the column id a predicate stores, not by its param', () => {
    const { fields } = columnFilterFields(
      'p.tsx',
      "const c = { id: 'updatedAt', meta: { filter: { type: 'date', param: 'updated_since', conditions: ['today'] } } }",
    )
    expect(fields.map((f) => [f.id, f.param])).toEqual([['updatedAt', 'updated_since']])
  })
})
