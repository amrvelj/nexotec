import { offeredPredicates, type FilterFieldDef, type FilterPredicate } from '@nexotec/ui-kit'

/** The contact list's standard views, its tabs (KAN-1206, UIR-03; Anto, 22.12.2026, answer 1 «A»). */
export type ContactViewId = 'all' | 'mine' | 'customerRole' | 'prospects' | 'blocked'

interface ContactViewDef {
  id: ContactViewId
  /** The view's filters, each `[fieldId, condition, value]`; «Alle» holds none. `ME` is the signed-in user. */
  filters: [string, string, string | boolean][]
}

const ME = '@me'

const CONTACT_VIEWS: ContactViewDef[] = [
  { id: 'all', filters: [] },
  // «Meine»: I am the Betreuer.
  { id: 'mine', filters: [['advisor', 'is', ME]] },
  // «Kunden»: the contacts holding the role «Kunde».
  { id: 'customerRole', filters: [['roles', 'is', 'customer']] },
  // «Interessenten»: the status Interessent.
  { id: 'prospects', filters: [['lifecycleStatus', 'is', 'prospect']] },
  // «Gesperrt»: «Gesperrt» or the credit block, the one «Sperre» column.
  { id: 'blocked', filters: [['blocks', 'is', true]] },
]

export interface ContactView {
  id: ContactViewId
  predicates: FilterPredicate[]
}

/**
 * The standard views the grid can apply: a view is a set of filters (ADR-058), so one whose filter
 * the served schema does not offer — or «Meine» before the user is known — is left out (ADR-102),
 * never shown as a tab that filters nothing.
 */
export function contactViews(fields: FilterFieldDef[], userId: string | null): ContactView[] {
  return CONTACT_VIEWS.flatMap((view) => {
    const predicates: FilterPredicate[] = view.filters.flatMap(([fieldId, condition, raw]) => {
      const field = fields.find((f) => f.id === fieldId)
      const value = raw === ME ? userId : raw
      if (!field || value === null) return []
      return [{ id: `${view.id}:${fieldId}`, fieldId, type: field.type, condition, value }]
    })
    const offered = offeredPredicates(predicates, fields)
    return offered.length === view.filters.length ? [{ id: view.id, predicates: offered }] : []
  })
}

const key = (p: FilterPredicate) =>
  JSON.stringify([p.fieldId, p.condition, p.value ?? null, p.valueTo ?? null, p.days ?? null, [...(p.values ?? [])].sort()])

/** The standard view whose filters are exactly these, or `null`: the tab shown as current. */
export function contactViewOf(predicates: FilterPredicate[], views: ContactView[]): ContactViewId | null {
  const held = predicates.map(key).sort().join('|')
  return views.find((view) => view.predicates.map(key).sort().join('|') === held)?.id ?? null
}
