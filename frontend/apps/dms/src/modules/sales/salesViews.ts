/**
 * The Sales list's standard views, its tabs (KAN-1207, UIR-04; ADR-377 (1)). Each is one of the
 * queues the list had as chips: the server answers it from its own parameter (`entityType`,
 * `unassigned`, `vehicleChanged`, `handovers`), ANDed with the filters and the search. One tab is
 * current at a time; a field's filter narrows within it.
 */
export type SalesViewId = 'all' | 'offers' | 'contracts' | 'unassigned' | 'vehicleChanged' | 'handovers'

export interface SalesView {
  id: SalesViewId
  /** The list's own query parameters for the view; «Alle» sends none. */
  params: Record<string, string>
}

export const SALES_VIEWS: SalesView[] = [
  { id: 'all', params: {} },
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

/** The view an own view was saved on (`SavedViewSnapshot.scope`); unknown or none is «Alle». */
export function salesViewOfScope(scope: string | undefined): SalesViewId {
  return scope && IDS.has(scope) ? (scope as SalesViewId) : 'all'
}

/** The URL patch that makes `id` the current view, dropping the older keys. */
export function salesViewUrlPatch(id: SalesViewId): Record<string, string | null> {
  return { view: id === 'all' ? null : id, type: null, owner: null, vehicle: null }
}

/** Sets the view's own parameters on a list request. */
export function applySalesView(params: URLSearchParams, id: SalesViewId) {
  const view = SALES_VIEWS.find((v) => v.id === id)
  for (const [key, value] of Object.entries(view?.params ?? {})) params.set(key, value)
}
