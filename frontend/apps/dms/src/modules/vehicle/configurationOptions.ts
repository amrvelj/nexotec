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
  /** The unit, shown inside the input at its right edge (KAN-923: never in
   * the label) and after the number in the read-only sheet (KAN-459); the
   * column's scale for a DECIMAL; and `year` / `yearMonth` for a year
   * (`2019`, never `2'019`) or a `YYYYMM` production month. */
  unit?: string
  fractionDigits?: number
  display?: 'year' | 'yearMonth'
  /** The catalogue's list price and its year: entered in the configurator,
   * left out of the read-only technical data — commercial data stays out of
   * it on the stock detail (KAN-459). */
  commercial?: true
}

/** KAN-923 (Anto, 2026-12-08, option 1; UI/UX Specification «Editable values
 * and the vehicle spec sheet») — the spec sheet's six named, foldable
 * sections, in this order, in the configurator's «Spezifikation» and in the
 * read-only technical data of the stock page, Vehicle 360 and the offer. */
export type SpecSectionId = 'vehicleType' | 'powertrain' | 'weights' | 'consumption' | 'dimensions' | 'registration'

/** The sheet's fields that are the configuration's own, not the spec
 * block's (ADR-071) nor one of the five coded fields. */
export type ConfigurationSheetFieldKey =
  | 'brandDisplayName'
  | 'modelGroupName'
  | 'variantName'
  | 'vin'
  | 'firstRegistrationDate'
  | 'mileageKm'

export type SpecSheetField =
  | { source: 'spec'; def: SpecFieldDef }
  | { source: 'coded'; key: CodedFieldKey }
  | { source: 'configuration'; key: ConfigurationSheetFieldKey }

export interface SpecSectionDef {
  id: SpecSectionId
  titleKey: string
  fields: SpecSheetField[]
}

const spec = (def: SpecFieldDef): SpecSheetField => ({ source: 'spec', def })
const coded = (key: CodedFieldKey): SpecSheetField => ({ source: 'coded', key })
const own = (key: ConfigurationSheetFieldKey): SpecSheetField => ({ source: 'configuration', key })

/**
 * FR-C-05 — every field of the ADR-071 spec block is enterable by hand; with
 * the five coded fields and the configuration's own (VIN, first
 * registration, mileage, a manual configuration's names) each sits in
 * exactly one section (`configurationOptions.sections.test.ts`). `kind`
 * drives which input renders. Fields that fit no section by name:
 * the catalogue codes, the classifications and the catalogue list price sit
 * with the type they describe («Fahrzeugtyp»), doors and seats with the
 * wheelbase («Abmessungen»), the mileage with the first registration and the
 * type-approval class («Zulassung»).
 */
export const SPEC_SECTIONS: SpecSectionDef[] = [
  {
    id: 'vehicleType',
    titleKey: 'configurator.spec.groups.vehicleType',
    fields: [
      own('brandDisplayName'),
      own('modelGroupName'),
      own('variantName'),
      coded('vehicleKind'),
      coded('fuelType'),
      coded('bodyStyle'),
      coded('drivetrain'),
      coded('transmission'),
      spec({ key: 'modelTypeName', kind: 'text' }),
      spec({ key: 'trimName', kind: 'text' }),
      spec({ key: 'modelYear', kind: 'int', display: 'year' }),
      spec({ key: 'productionFrom', kind: 'int', display: 'yearMonth' }),
      spec({ key: 'productionTo', kind: 'int', display: 'yearMonth' }),
      // KAN-587: «Fahrzeugklasse» is the size class (Kleinwagen … Luxusklasse);
      // the type-approval class (M1, N1 …) is its own field and list.
      spec({ key: 'vehicleClass', kind: 'ref', listCode: 'vehicle_class' }),
      spec({ key: 'valuationClassification', kind: 'ref', listCode: 'valuation_classification' }),
      spec({ key: 'werkscode', kind: 'text' }),
      spec({ key: 'importcode', kind: 'text' }),
      spec({ key: 'basePrice', kind: 'chf', commercial: true }),
      spec({ key: 'basePriceYear', kind: 'int', commercial: true }),
    ],
  },
  {
    id: 'powertrain',
    titleKey: 'configurator.spec.groups.powertrain',
    fields: [
      spec({ key: 'engineCycle', kind: 'ref', listCode: 'engine_cycle' }),
      spec({ key: 'displacementCcm', kind: 'int', unit: 'cm³' }),
      spec({ key: 'cylinders', kind: 'int' }),
      spec({ key: 'gears', kind: 'int' }),
      spec({ key: 'ps', kind: 'int' }),
      spec({ key: 'kw', kind: 'int' }),
      spec({ key: 'totalPs', kind: 'int' }),
      spec({ key: 'totalKw', kind: 'int' }),
      spec({ key: 'systemKw', kind: 'int' }),
    ],
  },
  {
    id: 'weights',
    titleKey: 'configurator.spec.groups.weights',
    fields: [
      spec({ key: 'weightEmptyKg', kind: 'int', unit: 'kg' }),
      spec({ key: 'weightTotalKg', kind: 'int', unit: 'kg' }),
      spec({ key: 'payloadKg', kind: 'int', unit: 'kg' }),
      spec({ key: 'towingCapacityKg', kind: 'int', unit: 'kg' }),
    ],
  },
  {
    id: 'consumption',
    titleKey: 'configurator.spec.groups.consumption',
    fields: [
      spec({ key: 'consumptionMixed', kind: 'decimal', unit: 'l/100 km', fractionDigits: 1 }),
      spec({ key: 'consumptionUrban', kind: 'decimal', unit: 'l/100 km', fractionDigits: 1 }),
      spec({ key: 'consumptionExtraUrban', kind: 'decimal', unit: 'l/100 km', fractionDigits: 1 }),
      spec({ key: 'consumptionNorm', kind: 'ref', listCode: 'consumption_norm' }),
      spec({ key: 'co2Gkm', kind: 'int', unit: 'g/km' }),
      spec({ key: 'emissionStandard', kind: 'ref', listCode: 'emission_standard' }),
      spec({ key: 'energyConsumptionKwh', kind: 'decimal', unit: 'kWh', fractionDigits: 1 }),
      spec({ key: 'batteryCapacityKwh', kind: 'decimal', unit: 'kWh', fractionDigits: 2 }),
      spec({ key: 'rangeKm', kind: 'int', unit: 'km' }),
      spec({ key: 'tankCapacityL', kind: 'int', unit: 'l' }),
    ],
  },
  {
    id: 'dimensions',
    titleKey: 'configurator.spec.groups.dimensions',
    fields: [
      spec({ key: 'doors', kind: 'int' }),
      spec({ key: 'seats', kind: 'int' }),
      spec({ key: 'wheelbaseMm', kind: 'int', unit: 'mm' }),
    ],
  },
  {
    id: 'registration',
    titleKey: 'configurator.spec.groups.registration',
    fields: [
      own('vin'),
      own('firstRegistrationDate'),
      own('mileageKm'),
      spec({ key: 'homologationClass', kind: 'ref', listCode: 'homologation_class' }),
    ],
  },
]

/** The spec block's fields of a section, in its order. */
export function specFieldsOf(section: SpecSectionDef): SpecFieldDef[] {
  return section.fields.flatMap((f) => (f.source === 'spec' ? [f.def] : []))
}

export const ALL_SPEC_FIELDS: SpecFieldDef[] = SPEC_SECTIONS.flatMap(specFieldsOf)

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
 * label where it exists, else `configurator.spec.fields.<key>`. A column
 * header that names its unit («Hubraum (cm³)», the grid's cells show bare
 * numbers) is not reused: the sheet's label never names one (KAN-923). */
const CATALOGUE_LABEL_KEYS = new Set([
  'trimName',
  'engineCycle',
  'cylinders',
  'gears',
  'ps',
  'kw',
  'vehicleClass',
  'emissionStandard',
  'doors',
  'seats',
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
