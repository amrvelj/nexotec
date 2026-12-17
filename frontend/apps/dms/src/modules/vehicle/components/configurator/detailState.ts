import type { CatalogueSpecificationRead } from '../../../../api/types'

export type CatalogueDetailName = keyof CatalogueSpecificationRead['details']
export type CatalogueDetailStateRead = CatalogueSpecificationRead['details'][CatalogueDetailName]

/** KAN-933 (Anto, 2026-12-15, Q2 A): a `notInContract` detail the provider
 * refused with its own 403 (any note but `entitlement_absent`). auto-i's 403
 * is no licence statement (ADR-251), so it reads «Abfrage vom Anbieter
 * abgelehnt», as the catalogue browse does (KAN-767). Only `entitlement_absent`
 * (nothing was sent: the option is recorded as not granted, today a person's
 * declared statement) keeps «Nicht in Ihrem Vertrag». The API state is unchanged. */
export function isProviderRefusal(state: Pick<CatalogueDetailStateRead, 'state' | 'note'>): boolean {
  return state.state === 'notInContract' && state.note !== ENTITLEMENT_ABSENT
}

/** The `configurator.details` sub-key a state reads under: its own name, or
 * `providerRefused` for the provider's own 403 (KAN-933). */
export function detailStateTextKey(state: Pick<CatalogueDetailStateRead, 'state' | 'note'>): string {
  return isProviderRefusal(state) ? 'providerRefused' : state.state
}

/** The key under `configurator.details.state` for a detail's state. */
export function detailStateLabelKey(state: Pick<CatalogueDetailStateRead, 'state' | 'note'>): string {
  return `configurator.details.state.${detailStateTextKey(state)}`
}

/** KAN-211 (ADR-123): the notes the backend writes on a detail state
 * (`catalogue_details.py`), each with its own text; a note outside this list
 * (any other failure's class name) is for the call log, never the screen.
 *
 * KAN-598 (Anto, 2026-11-11, option A): `ProviderRequestError` is the note
 * `_load_one` writes on a `present` detail the provider refused with a
 * 400/422 (`CatalogueDetailStateRead.note` documents it as one of the
 * present notes). It reads as one translated line — the class name itself
 * never reaches the screen — so the refusal is not mistaken for a clean
 * empty load. */
/** The note `catalogue_details.py` writes when the probe, not the provider, decided. */
export const ENTITLEMENT_ABSENT = 'entitlement_absent'

export const DETAIL_NOTE_I18N_KEY: Record<string, string> = {
  [ENTITLEMENT_ABSENT]: 'configurator.details.notes.entitlementAbsent',
  variant_unknown_at_provider: 'configurator.details.notes.variantUnknownAtProvider',
  energy_label_ambiguous: 'configurator.details.notes.energyLabelAmbiguous',
  ProviderRequestError: 'configurator.details.notes.providerRequestRefused',
  // KAN-917: a 200 whose rows carry no row of the FzKey asked — not a vanished key.
  ProviderAnswerOutOfScopeError: 'configurator.details.notes.providerAnswerOutOfScope',
  // KAN-977: a 200 with no row for the key asked — not a vanished key either (only a 404 is).
  ProviderAnswerEmptyError: 'configurator.details.notes.providerAnswerEmpty',
}

/** KAN-982 (ADR-251): the note on a `notLoaded` tyre or energy-label detail
 * of a car with no Typenschein — nothing can be asked, so the notice says
 * why instead of «noch nicht geladen». */
export const TYPE_APPROVAL_REQUIRED = 'type_approval_required'

/** KAN-1013 (Anto, 2026-12-05): the note on a `notLoaded` tyre or
 * energy-label detail at a Betrieb with no enabled vehicle-data connection —
 * they come with an auto-i-dat connection, so the notice says that instead of
 * «Kein Typenschein» (a Typenschein brings nothing there). */
export const PROVIDER_CONNECTION_REQUIRED = 'provider_connection_required'

/** Whether a loaded (`present`) detail carries a note worth a line on
 * screen — the provider's coherent «nothing» (a key it no longer lists, a
 * request it refused). */
export function hasNoteToShow(state: CatalogueDetailStateRead): boolean {
  return state.note != null && Object.hasOwn(DETAIL_NOTE_I18N_KEY, state.note)
}
