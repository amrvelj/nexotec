import { api } from './client'

/** The page size each request asks for: the API's maximum (`pagination_max_limit`). */
export const EVERY_PAGE_LIMIT = 100
/** A guard against a cursor that never ends, never a cut-off: past it the read fails, said as a load error. */
export const EVERY_PAGE_MAX_PAGES = 50

/**
 * KAN-953 — every row of a cursor-paged list, page after page, for a screen
 * that must show them all at once (the deals grid folds an offer into its
 * contract, which needs both lists whole). A list longer than
 * `EVERY_PAGE_MAX_PAGES` pages is an error, never a silent subset.
 */
/** More pages than `EVERY_PAGE_MAX_PAGES`: final, so a host does not retry it. */
export class TooManyPagesError extends Error {}

export async function fetchEveryPage<T>(path: string): Promise<{ items: T[] }> {
  const items: T[] = []
  let cursor: string | null = null
  for (let page = 0; page < EVERY_PAGE_MAX_PAGES; page += 1) {
    const params = new URLSearchParams({ limit: String(EVERY_PAGE_LIMIT) })
    if (cursor) params.set('cursor', cursor)
    const separator = path.includes('?') ? '&' : '?'
    const answer: { items: T[]; nextCursor?: string | null } = await api.get(`${path}${separator}${params.toString()}`)
    items.push(...answer.items)
    cursor = answer.nextCursor ?? null
    if (!cursor) return { items }
  }
  throw new TooManyPagesError(`More than ${EVERY_PAGE_MAX_PAGES} pages at ${path}.`)
}
