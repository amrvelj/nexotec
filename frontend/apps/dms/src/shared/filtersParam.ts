import type { FilterPredicate } from '@nexotec/ui-kit'

/** One predicate as a URL or saved view may carry it: an object naming its id, field, type and
 * condition as strings. Whether the grid offers that field and condition is the kit's
 * `offeredPredicates` (ADR-102), applied by each grid after this. */
function isPredicateShaped(value: unknown): value is FilterPredicate {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return false
  const candidate = value as Record<string, unknown>
  return (
    typeof candidate.id === 'string' &&
    typeof candidate.fieldId === 'string' &&
    typeof candidate.type === 'string' &&
    typeof candidate.condition === 'string'
  )
}

/**
 * KAN-1241 — a grid's filters as its URL parameter carries them (ADR-056): a JSON array of
 * predicates. The one reader every grid uses, so a malformed parameter is treated alike
 * everywhere: no parameter, JSON that does not parse (a hand-edited or cut URL) or anything but
 * an array opens with no filters, never a crash; an entry that is not a predicate's shape is
 * left out and the others kept. A well-formed predicate on a field or condition the grid does
 * not offer is returned as it stands — the grid narrows it away with `offeredPredicates`
 * (ADR-102), quietly.
 */
export function parseFiltersParam(raw: string | null | undefined): FilterPredicate[] {
  if (!raw) return []
  let parsed: unknown
  try {
    parsed = JSON.parse(raw)
  } catch {
    return []
  }
  return Array.isArray(parsed) ? parsed.filter(isPredicateShaped) : []
}
