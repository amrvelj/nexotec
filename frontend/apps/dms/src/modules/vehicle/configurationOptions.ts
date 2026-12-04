import type { CatalogueBrowseMode, VehicleSpecBlockRead } from '../../api/types'

export type ConfiguratorMode = CatalogueBrowseMode // 'build' | 'record'

export function configuratorModeOptions(t: (k: string) => string): { value: ConfiguratorMode; label: string }[] {
  return [
    { value: 'build', label: t('configurator.mode.build') },
    { value: 'record', label: t('configurator.mode.record') },
  ]
}

// `chf` is a CHF amount: it renders through the kit's ChfInput (KAN-168).
export type SpecFieldKind = 'int' | 'decimal' | 'chf' | 'text' | 'ref'

export interface SpecFieldDef {
  /** key on `VehicleSpecBlockRead` (camelCase) */
  key: keyof VehicleSpecBlockRead
  kind: SpecFieldKind
  /** reference list code, for `kind: 'ref'` */
  listCode?: string
  /** KAN-459 — how the read-only technical block shows the value: the unit
   * after the number (a label that already ends in `(<unit>)` drops it
   * there), the column's scale for a DECIMAL, and `year` / `yearMonth` for
   * a year (`2019`, never `2'019`) or a `YYYYMM` production month. */
  unit?: string
  fractionDigits?: number
  display?: 'year' | 'yearMonth'
  /** i18n key under `configurator.spec.<key>` — falls back to
   * `catalogueBrowse.columns.<key>` where a label already exists */
}

/**
 * FR-C-05 — every field of the ADR-071 spec block is enterable by hand.
 * Grouped for the form; the grouping matches the model's own comment
 * blocks. `kind` drives which input renders.
 */
export const SPEC_FIELD_GROUPS: { titleKey: string; fields: SpecFieldDef[] }[] = [
  {
    titleKey: 'configurator.spec.groups.identity',
    fields: [
      { key: 'modelTypeName', kind: 'text' },
      { key: 'trimName', kind: 'text' },
      { key: 'modelYear', kind: 'int', display: 'year' },
      { key: 'productionFrom', kind: 'int', display: 'yearMonth' },
      { key: 'productionTo', kind: 'int', display: 'yearMonth' },
    ],
  },
  {
    titleKey: 'configurator.spec.groups.powertrain',
    fields: [
      { key: 'engineCycle', kind: 'ref', listCode: 'engine_cycle' },
      { key: 'displacementCcm', kind: 'int', unit: 'cm³' },
      { key: 'cylinders', kind: 'int' },
      { key: 'gears', kind: 'int' },
      { key: 'ps', kind: 'int' },
      { key: 'kw', kind: 'int' },
      { key: 'totalPs', kind: 'int' },
      { key: 'totalKw', kind: 'int' },
      { key: 'systemKw', kind: 'int' },
    ],
  },
  {
    titleKey: 'configurator.spec.groups.classification',
    fields: [
      // KAN-587: «Fahrzeugklasse» is the size class (Kleinwagen … Luxusklasse);
      // the type-approval class (M1, N1 …) is its own field and list.
      { key: 'vehicleClass', kind: 'ref', listCode: 'vehicle_class' },
      { key: 'homologationClass', kind: 'ref', listCode: 'homologation_class' },
      { key: 'valuationClassification', kind: 'ref', listCode: 'valuation_classification' },
      { key: 'emissionStandard', kind: 'ref', listCode: 'emission_standard' },
    ],
  },
  {
    titleKey: 'configurator.spec.groups.dimensions',
    fields: [
      { key: 'doors', kind: 'int' },
      { key: 'seats', kind: 'int' },
      { key: 'weightEmptyKg', kind: 'int', unit: 'kg' },
      { key: 'weightTotalKg', kind: 'int', unit: 'kg' },
      { key: 'payloadKg', kind: 'int', unit: 'kg' },
      { key: 'towingCapacityKg', kind: 'int', unit: 'kg' },
      { key: 'wheelbaseMm', kind: 'int', unit: 'mm' },
    ],
  },
  {
    titleKey: 'configurator.spec.groups.consumption',
    fields: [
      { key: 'consumptionMixed', kind: 'decimal', unit: 'l/100 km', fractionDigits: 1 },
      { key: 'consumptionUrban', kind: 'decimal', unit: 'l/100 km', fractionDigits: 1 },
      { key: 'consumptionExtraUrban', kind: 'decimal', unit: 'l/100 km', fractionDigits: 1 },
      { key: 'consumptionNorm', kind: 'ref', listCode: 'consumption_norm' },
      { key: 'co2Gkm', kind: 'int', unit: 'g/km' },
      { key: 'energyConsumptionKwh', kind: 'decimal', unit: 'kWh', fractionDigits: 1 },
      { key: 'batteryCapacityKwh', kind: 'decimal', unit: 'kWh', fractionDigits: 2 },
      { key: 'rangeKm', kind: 'int', unit: 'km' },
      { key: 'tankCapacityL', kind: 'int', unit: 'l' },
    ],
  },
  {
    titleKey: 'configurator.spec.groups.codes',
    fields: [
      { key: 'werkscode', kind: 'text' },
      { key: 'importcode', kind: 'text' },
    ],
  },
  {
    titleKey: 'configurator.spec.groups.price',
    fields: [
      { key: 'basePrice', kind: 'chf' },
      { key: 'basePriceYear', kind: 'int' },
    ],
  },
]

export const ALL_SPEC_FIELDS: SpecFieldDef[] = SPEC_FIELD_GROUPS.flatMap((g) => g.fields)

/** KAN-459 — the read-only technical block (PRD-Stock FR-I-07 block 2):
 * the same registry, grouped the same way, minus the commercial `price`
 * group — commercial data stays last and collapsed on the stock detail. */
export const TECHNICAL_SPEC_GROUPS: { titleKey: string; fields: SpecFieldDef[] }[] = SPEC_FIELD_GROUPS.filter(
  (g) => g.titleKey !== 'configurator.spec.groups.price',
)

/** KAN-96 — the five coded fields. They sit on the configuration itself,
 * not in the spec block (exactly like `CatalogueVariantRead`), and each
 * holds an active value of the reference list of the same name: the API
 * refuses anything else (422). On a manual configuration they are picked
 * from that list, never typed. */
export type CodedFieldKey = 'vehicleKind' | 'fuelType' | 'bodyStyle' | 'drivetrain' | 'transmission'

export const CODED_FIELDS: { key: CodedFieldKey; listCode: string; labelKey: string }[] = [
  { key: 'vehicleKind', listCode: 'vehicle_kind', labelKey: 'configurator.spec.fields.vehicleKind' },
  { key: 'fuelType', listCode: 'fuel_type', labelKey: 'catalogueBrowse.columns.fuelType' },
  { key: 'bodyStyle', listCode: 'body_style', labelKey: 'catalogueBrowse.columns.bodyStyle' },
  { key: 'drivetrain', listCode: 'drivetrain', labelKey: 'configurator.spec.fields.drivetrain' },
  { key: 'transmission', listCode: 'transmission', labelKey: 'catalogueBrowse.columns.transmission' },
]

export const CODED_REF_LIST_CODES: string[] = CODED_FIELDS.map((f) => f.listCode)

export const SPEC_REF_LIST_CODES: string[] = Array.from(
  new Set(ALL_SPEC_FIELDS.filter((f) => f.kind === 'ref').map((f) => f.listCode!)),
)

/** i18n key for a spec field's label — reuse the catalogue-browse column
 * label where it exists, else `configurator.spec.fields.<key>`. */
const CATALOGUE_LABEL_KEYS = new Set([
  'trimName',
  'engineCycle',
  'displacementCcm',
  'cylinders',
  'gears',
  'ps',
  'kw',
  'vehicleClass',
  'emissionStandard',
  'doors',
  'seats',
  'co2Gkm',
  'basePrice',
  'modelYear',
  'productionFrom',
  'productionTo',
])

/** A `YYYYMM` production month as the screen shows it — `04.2026` (KAN-917:
 * the form once showed `202604` where the grid shows the year 2026). */
export function formatYearMonth(value: number | string): string {
  const raw = String(value).padStart(6, '0')
  return `${raw.slice(4, 6)}.${raw.slice(0, 4)}`
}

/** `MM.JJJJ` (or `M.JJJJ`) back to `YYYYMM`; `null` for an empty field,
 * `undefined` for anything else — not a month, never sent. */
export function parseYearMonth(text: string): number | null | undefined {
  const trimmed = text.trim()
  if (trimmed === '') return null
  const match = /^(\d{1,2})\.(\d{4})$/.exec(trimmed)
  if (!match) return undefined
  const month = Number(match[1])
  const year = Number(match[2])
  if (month < 1 || month > 12 || year < 1900) return undefined
  return year * 100 + month
}

export function specFieldLabelKey(key: string): string {
  if (key === 'basePrice') return 'catalogueBrowse.columns.basePrice'
  if (CATALOGUE_LABEL_KEYS.has(key)) return `catalogueBrowse.columns.${key}`
  return `configurator.spec.fields.${key}`
}
