/**
 * The Sales list's standard views, its tabs (KAN-1207, UIR-04; ADR-377 (1)). Each is one of the
 * queues the list had as chips: the server answers it from its own parameter (`entityType`,
 * `unassigned`, `vehicleChanged`, `handovers`), ANDed with the filters and the search. One tab is
 * current at a time; a field's filter narrows within it.
 */
export type SalesViewId = 'all' | 'mine' | 'offers' | 'contracts' | 'unassigned' | 'vehicleChanged' | 'handovers'

/** Stands for the signed-in user's id in a view's parameters. */
const ME = '@me'

export interface SalesView {
  id: SalesViewId
  /** The list's own query parameters for the view; «Alle» sends none. `ME` is the signed-in user. */
  params: Record<string, string>
}

// The tabs Anto chose (24.12.2026, answer C): today's queues and «Meine».
export const SALES_VIEWS: SalesView[] = [
  { id: 'all', params: {} },
  // «Meine»: I am the responsible seller (`ownerUserId`, KAN-200).
  { id: 'mine', params: { ownerUserId: ME } },
  { id: 'offers', params: { entityType: 'offer' } },
  { id: 'contracts', params: { entityType: 'contract' } },
  // KAN-200 (FR-A-37): deals whose seller left and were handed to nobody.
  { id: 'unassigned', params: { unassigned: 'true' } },
  // KAN-553 (ADR-115): deals whose stock car changed after they were priced.
  { id: 'vehicleChanged', params: { vehicleChanged: 'true' } },
  // KAN-1375 (H-11): the signed contracts, by the agreed handover day and time.
  { id: 'handovers', params: { handovers: 'true' } },
]

const IDS = new Set<string>(SALES_VIEWS.map((v) => v.id))

/** The tabs the line shows: «Meine» only once the signed-in user is known (ADR-102: never a tab that filters nothing). */
export function salesViews(userId: string | null): SalesView[] {
  return SALES_VIEWS.filter((v) => userId !== null || !Object.values(v.params).includes(ME))
}

/**
 * The view a URL names (`view=…`; ADR-056, the tab lives in the URL). A link from before the tabs
 * — `type=offer|contract`, `owner=unassigned`, `vehicle=changed` — still opens its queue.
 */
export function salesViewFromUrl(params: URLSearchParams): SalesViewId {
  const view = params.get('view')
  if (view && IDS.has(view)) return view as SalesViewId
  const type = params.get('type')
  if (type === 'offer') return 'offers'
  if (type === 'contract') return 'contracts'
  if (params.get('owner') === 'unassigned') return 'unassigned'
  if (params.get('vehicle') === 'changed') return 'vehicleChanged'
  return 'all'
}

/**
 * The view an own view was saved on (`SavedViewSnapshot.scope`, ADR-416): none is «Alle»; a tab this
 * list no longer has is `null` — the view opens «Alle» and, like a narrowed filter, is no tab's (ADR-102).
 */
export function salesViewOfScope(scope: string | undefined): SalesViewId | null {
  if (!scope) return 'all'
  return IDS.has(scope) ? (scope as SalesViewId) : null
}

/** The URL patch that makes `id` the current view, dropping the older keys. */
export function salesViewUrlPatch(id: SalesViewId): Record<string, string | null> {
  return { view: id === 'all' ? null : id, type: null, owner: null, vehicle: null }
}

/** Sets the view's own parameters on a list request; «Meine» without a known user sets nothing. */
export function applySalesView(params: URLSearchParams, id: SalesViewId, userId: string | null) {
  const view = SALES_VIEWS.find((v) => v.id === id)
  for (const [key, value] of Object.entries(view?.params ?? {})) {
    if (value !== ME) params.set(key, value)
    else if (userId !== null) params.set(key, userId)
  }
}
