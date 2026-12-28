import { ALL_SPEC_FIELDS, type CodedFieldKey, type ConfiguratorMode } from '../../configurationOptions'
import type {
  CatalogueOptionRead,
  CatalogueSpecificationRead,
  CatalogueVariantRead,
  ConfigurationMatchMethod,
  ConfigurationOptionInput,
  ConfigurationOptionRead,
  ConfigurationRead,
  UnmappedCodeRead,
  VehicleSpecBlockRead,
} from '../../../../api/types'
import type { IdentifiedStart } from './IdentificationPanel'
import { mileageKm } from '../../../../shared/mileage'

export type CodedValues = Record<CodedFieldKey, string | null>

export type Phase = 'find' | 'configure'
export type Section = 'specification' | 'options' | 'colour' | 'images' | 'summary'

export interface Draft {
  source: 'provider' | 'manual'
  catalogueVariantId: string | null
  brandDisplayName: string | null
  modelGroupName: string | null
  variantName: string | null
  spec: VehicleSpecBlockRead
  /** spec keys the advisor changed after a catalogue copy, named as `spec` names them (ADR-468) */
  overridden: Set<string>
  /** KAN-96 — the five coded fields. Picked from their reference lists on a
   * manual configuration, all five required (Anto, 2026-10-12); on a
   * provider one they are the catalogue's, shown read-only and never sent
   * back (the API refuses a change, `coded_field_locked`). */
  coded: CodedValues
  /** KAN-1604 — which empty coded fields the provider did send, as the variant
   * or the saved configuration names them; empty on a manual configuration. */
  unmappedCodes: UnmappedCodeRead[]
  vin: string
  firstRegistrationDate: string
  mileageKm: string
  exteriorColour: string
  interiorColour: string
  /** KAN-211 — the hand-named colour types (`ColourWheelsFields`); `''` is not set. */
  exteriorColourType: string
  interiorColourType: string
  /** Empty string means "not set" (matches `mileageKm`'s own convention) —
   * `''` never reaches the wire as `NaN`, `save()` maps it to `null`. */
  exteriorColourSurcharge: string
  interiorColourSurcharge: string
  wheels: string
  wheelsSurcharge: string
  notes: string
  /** C-D (KAN-42) — what identification established, kept as observed
   * data, and how the car was identified (kept permanently). */
  licencePlate: string
  stammnummer: string
  typeApprovalNumber: string
  matchMethod: ConfigurationMatchMethod | null
  confirmedBestMatchCode: number | null
  /** Explicit overrides only (KAN-43/C-E) — see `OptionsTabProps.selected`'s
   * own doc comment for what "explicit" means here. */
  selectedOptions: Map<string, ConfigurationOptionInput>
}

const EMPTY_SPEC: VehicleSpecBlockRead = {}

function codedFrom(source: CodedValues): CodedValues {
  return {
    vehicleKind: source.vehicleKind,
    fuelType: source.fuelType,
    bodyStyle: source.bodyStyle,
    drivetrain: source.drivetrain,
    transmission: source.transmission,
  }
}

export function draftFromVariant(v: CatalogueVariantRead): Draft {
  return {
    source: 'provider',
    catalogueVariantId: v.id,
    brandDisplayName: v.brandDisplayName,
    modelGroupName: v.modelGroupName,
    variantName: v.variantName,
    spec: { ...v.spec },
    overridden: new Set(),
    coded: codedFrom(v),
    unmappedCodes: v.unmappedCodes ?? [],
    vin: '',
    firstRegistrationDate: '',
    mileageKm: '',
    exteriorColour: '',
    interiorColour: '',
    exteriorColourType: '',
    interiorColourType: '',
    exteriorColourSurcharge: '',
    interiorColourSurcharge: '',
    wheels: '',
    wheelsSurcharge: '',
    notes: '',
    licencePlate: '',
    stammnummer: '',
    typeApprovalNumber: '',
    matchMethod: null,
    confirmedBestMatchCode: null,
    selectedOptions: new Map(),
  }
}

export function emptyManualDraft(): Draft {
  return {
    source: 'manual',
    catalogueVariantId: null,
    brandDisplayName: '',
    modelGroupName: '',
    variantName: '',
    spec: { ...EMPTY_SPEC },
    overridden: new Set(),
    coded: { vehicleKind: null, fuelType: null, bodyStyle: null, drivetrain: null, transmission: null },
    unmappedCodes: [],
    vin: '',
    firstRegistrationDate: '',
    mileageKm: '',
    exteriorColour: '',
    interiorColour: '',
    exteriorColourType: '',
    interiorColourType: '',
    exteriorColourSurcharge: '',
    interiorColourSurcharge: '',
    wheels: '',
    wheelsSurcharge: '',
    notes: '',
    licencePlate: '',
    stammnummer: '',
    typeApprovalNumber: '',
    matchMethod: null,
    confirmedBestMatchCode: null,
    selectedOptions: new Map(),
  }
}

/** KAN-1316 (ADR-469) — the catalogue's values as they are stored now, under a draft that is not saved
 * yet: opening the car is what made the provider's full data arrive. A field the advisor changed or cleared
 * meanwhile stays theirs; what identification established is untouched. */
export function withCatalogueValues(draft: Draft, v: CatalogueVariantRead): Draft {
  if (draft.source !== 'provider' || draft.catalogueVariantId !== v.id) return draft
  const spec: Record<string, unknown> = { ...v.spec }
  for (const key of draft.overridden) spec[key] = (draft.spec as Record<string, unknown>)[key]
  return {
    ...draft,
    brandDisplayName: v.brandDisplayName,
    modelGroupName: v.modelGroupName,
    variantName: v.variantName,
    spec: spec as VehicleSpecBlockRead,
    coded: codedFrom(v),
    unmappedCodes: v.unmappedCodes ?? [],
  }
}

/** C-F — reopening a saved configuration: phase 2, every field as stored,
 * catalogue options keyed by the variant option they came from. */
export function draftFromRead(c: ConfigurationRead): Draft {
  const selectedOptions = new Map<string, ConfigurationOptionInput>()
  for (const o of c.options) {
    if (o.variantOptionId) {
      selectedOptions.set(o.variantOptionId, {
        variantOptionId: o.variantOptionId,
        optionCode: o.optionCode,
        description: o.description,
        optionGroup: o.optionGroup,
        price: o.price,
        isIncluded: o.isIncluded,
        isPackage: o.isPackage,
        selected: o.selected,
        equipmentFeatures: [...o.equipmentFeatures],
      })
    }
  }
  return {
    source: c.source,
    catalogueVariantId: c.catalogueVariantId,
    brandDisplayName: c.brandDisplayName,
    modelGroupName: c.modelGroupName,
    variantName: c.variantName,
    spec: { ...c.spec },
    overridden: new Set(c.overriddenFields),
    coded: codedFrom(c),
    unmappedCodes: c.unmappedCodes ?? [],
    vin: c.vin ?? '',
    firstRegistrationDate: c.firstRegistrationDate ?? '',
    mileageKm: c.mileageKm != null ? String(c.mileageKm) : '',
    exteriorColour: c.exteriorColour ?? '',
    interiorColour: c.interiorColour ?? '',
    exteriorColourType: c.exteriorColourType ?? '',
    interiorColourType: c.interiorColourType ?? '',
    exteriorColourSurcharge: c.exteriorColourSurcharge ?? '',
    interiorColourSurcharge: c.interiorColourSurcharge ?? '',
    wheels: c.wheels ?? '',
    wheelsSurcharge: c.wheelsSurcharge ?? '',
    notes: c.notes ?? '',
    licencePlate: c.licencePlate ?? '',
    stammnummer: c.stammnummer ?? '',
    typeApprovalNumber: c.typeApprovalNumber ?? '',
    matchMethod: c.matchMethod,
    confirmedBestMatchCode: null,
    selectedOptions,
  }
}

/** KAN-1703 — a re-sync's answer under a draft that holds unsaved entries. The ticked spec fields take
 * the catalogue's value (also over the advisor's own); every other field the advisor changed since
 * `saved` (the configuration as last opened or saved) keeps the typed value, and with it its
 * «overridden» mark; the rest, and the version, are the answer's. As KAN-1316's `withCatalogueValues`,
 * field by field. */
export function withResyncApplied(
  draft: Draft,
  saved: Draft | null,
  config: ConfigurationRead,
  ticked: ReadonlySet<string>,
): Draft {
  const fresh = draftFromRead(config)
  if (saved === null) return fresh
  const changed = (mine: unknown, was: unknown) => valueText(mine) !== valueText(was)
  const result: Draft = { ...fresh }
  const keep = result as unknown as Record<string, unknown>
  const mine = draft as unknown as Record<string, unknown>
  const was = saved as unknown as Record<string, unknown>
  for (const key of Object.keys(fresh) as (keyof Draft)[]) {
    if (key === 'spec' || key === 'coded' || key === 'overridden') continue
    if (changed(mine[key], was[key])) keep[key] = mine[key]
  }
  const spec: Record<string, unknown> = { ...fresh.spec }
  const overridden = new Set(fresh.overridden)
  const draftSpec = draft.spec as Record<string, unknown>
  const savedSpec = saved.spec as Record<string, unknown>
  for (const key of new Set([...Object.keys(draftSpec), ...Object.keys(savedSpec)])) {
    if (ticked.has(key) || !changed(draftSpec[key], savedSpec[key])) continue
    spec[key] = draftSpec[key]
    if (draft.overridden.has(key)) overridden.add(key)
  }
  const coded: CodedValues = { ...fresh.coded }
  for (const key of Object.keys(coded) as CodedFieldKey[]) {
    if (!ticked.has(key) && changed(draft.coded[key], saved.coded[key])) coded[key] = draft.coded[key]
  }
  return { ...result, spec: spec as VehicleSpecBlockRead, coded, overridden }
}

const valueText = (value: unknown): string =>
  JSON.stringify(value ?? null, (_key, v: unknown) => (v instanceof Map ? [...v.entries()] : v instanceof Set ? [...v].sort() : v)) ?? ''

/** A draft as text, so «differs from what was opened» is one comparison (its options are a Map, its
 * overridden fields a Set). */
export const draftText = (draft: Draft | null): string =>
  draft === null
    ? ''
    : JSON.stringify(draft, (_key, value: unknown) =>
        value instanceof Map ? [...value.entries()] : value instanceof Set ? [...value].sort() : value,
      )

export function withObserved(draft: Draft, start: IdentifiedStart): Draft {
  const o = start.observed
  return {
    ...draft,
    vin: o.vin ?? draft.vin,
    licencePlate: o.licencePlate ?? '',
    stammnummer: o.stammnummer ?? '',
    typeApprovalNumber: o.typeApprovalNumber ?? '',
    firstRegistrationDate: o.firstRegistrationDate ?? draft.firstRegistrationDate,
    matchMethod: start.matchMethod,
    confirmedBestMatchCode: start.confirmedBestMatchCode ?? null,
  }
}

const SPEC_FIELD_KEYS = new Set(ALL_SPEC_FIELDS.map((f) => f.key as string))

/** The spec fields the advisor changed after a catalogue copy — a cleared
 * one as `null`, which the API reads as "clear it" (KAN-247). A name this
 * screen has no field for is left out: looked up in `spec` it finds nothing,
 * and sent as `null` it would erase the stored value (KAN-1612). */
export function pickSpec(spec: VehicleSpecBlockRead, keys: Set<string>): Record<string, unknown> {
  const out: Record<string, unknown> = {}
  for (const k of keys) if (SPEC_FIELD_KEYS.has(k)) out[k] = emptyToNull((spec as Record<string, unknown>)[k])
  return out
}

/** A manual configuration's whole spec block, every empty field as `null`:
 * a field the advisor cleared is cleared on the server too (KAN-247); one
 * that was never set is null on both sides, which changes nothing. */
export function fullSpec(spec: VehicleSpecBlockRead): Record<string, unknown> {
  const out: Record<string, unknown> = {}
  for (const [k, v] of Object.entries(spec)) out[k] = emptyToNull(v)
  return out
}

function emptyToNull(v: unknown): unknown {
  return v === undefined || v === '' ? null : v
}

export function toConfigurationOptionInput(option: CatalogueOptionRead): ConfigurationOptionInput {
  return {
    variantOptionId: option.id,
    optionCode: option.optionCode,
    description: option.description,
    optionGroup: option.optionGroup,
    price: option.price,
    isIncluded: option.isIncluded,
    isPackage: option.isPackage,
    selected: true,
    equipmentFeatures: [...option.equipmentFeatures],
  }
}

/** Every included option (always) plus whatever the advisor explicitly
 * selected — see `OptionsTabProps.selected`'s own doc comment on why the
 * draft only ever tracks explicit overrides. */
export function finalOptionsPayload(
  draft: Draft,
  spec: CatalogueSpecificationRead | undefined,
): ConfigurationOptionInput[] {
  if (!spec) return []
  return spec.options
    .filter((o) => o.isIncluded || draft.selectedOptions.get(o.id)?.selected === true)
    .map((o) => draft.selectedOptions.get(o.id) ?? toConfigurationOptionInput(o))
}

function previewOptions(draft: Draft, spec: CatalogueSpecificationRead | undefined): ConfigurationOptionRead[] {
  return finalOptionsPayload(draft, spec).map((o, sequence) => ({
    id: o.variantOptionId ?? `preview-${sequence}`,
    sequence,
    variantOptionId: o.variantOptionId ?? null,
    optionCode: o.optionCode ?? null,
    description: o.description,
    optionGroup: o.optionGroup ?? null,
    price: o.price != null ? String(o.price) : null,
    isIncluded: o.isIncluded ?? false,
    isPackage: o.isPackage ?? false,
    selected: o.selected ?? true,
    equipmentFeatures: o.equipmentFeatures ?? [],
    // KAN-595: the catalogue row's own texts, so the preview names the option
    // as the saved configuration will (the server copies the same row's).
    descriptions: spec?.options.find((c) => c.id === o.variantOptionId)?.descriptions,
  }))
}

/** A client-side `ConfigurationRead` shape for the summary card preview,
 * before the draft is saved. */
export function previewRead(draft: Draft, mode: ConfiguratorMode, spec: CatalogueSpecificationRead | undefined): ConfigurationRead {
  return {
    id: 'draft',
    tenantId: 'draft',
    source: draft.source,
    mode,
    catalogueMatchStatus:
      draft.source !== 'provider'
        ? 'unverified'
        : draft.confirmedBestMatchCode === 2
          ? 'best_match_confirmed'
          : 'matched',
    matchMethod: draft.matchMethod ?? (draft.source === 'provider' ? 'catalogue_browse' : 'manual'),
    catalogueVariantId: draft.catalogueVariantId,
    catalogueVariantLabel: null,
    vehicleId: null,
    vehicleLabel: null,
    vin: draft.vin || null,
    stammnummer: draft.stammnummer || null,
    typeApprovalNumber: draft.typeApprovalNumber || null,
    firstRegistrationDate: draft.firstRegistrationDate || null,
    licencePlate: draft.licencePlate || null,
    mileageKm: mileageKm(draft.mileageKm),
    brandDisplayName: draft.brandDisplayName,
    modelGroupName: draft.modelGroupName,
    variantName: draft.variantName,
    exteriorColour: draft.exteriorColour || null,
    interiorColour: draft.interiorColour || null,
    exteriorColourType: draft.exteriorColourType || null,
    interiorColourType: draft.interiorColourType || null,
    exteriorColourSurcharge: draft.exteriorColourSurcharge || null,
    interiorColourSurcharge: draft.interiorColourSurcharge || null,
    wheels: draft.wheels || null,
    wheelsSurcharge: draft.wheelsSurcharge || null,
    ...draft.coded,
    spec: draft.spec,
    overriddenFields: [...draft.overridden],
    // As the server will name them: a field the advisor set or cleared is theirs.
    unmappedCodes: draft.unmappedCodes.filter((unmapped) => !draft.overridden.has(unmapped.field)),
    options: previewOptions(draft, spec),
    notes: draft.notes || null,
    version: 0,
    createdAt: new Date().toISOString(),
    updatedAt: new Date().toISOString(),
  }
}
