/** KAN-571: the row menu's actions that open the Details tabs' own dialogs. */
export type DetailsTabAction = 'stornoPurchase' | 'attachConfiguration' | 'editConfiguration'

/** KAN-1265 PR 14 (Anto, 21.12.2026): the car page's tab a header action runs on — «Einkauf stornieren» on
 * «Übersicht», the configuration's on «Technik & Ausstattung». */
export const DETAILS_ACTION_PART: Record<DetailsTabAction, DetailsTabPart> = {
  stornoPurchase: 'overview',
  attachConfiguration: 'technical',
  editConfiguration: 'technical',
}

/** KAN-1265 PR 14: what the Details tab held, as two of the six tabs — «Übersicht» (the facts, prices,
 * identity, the order, «Einkauf» and, beside it on the page, the Verlauf) and «Technik & Ausstattung» (the
 * configuration with its technical data; the equipment list beside it on the page). */
export type DetailsTabPart = 'overview' | 'technical'
